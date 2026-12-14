"""Universe cleaning: one primary listing per company, filters (offline, synthetic data)."""

import pandas as pd
import pytest

from comps.peers.universe import (
    ALIAS_COLUMNS,
    Universe,
    build_universe,
    filter_classification,
    filter_region,
    listing_country,
    normalize_name,
    region_of,
    size_buckets_for,
)

COLS = ["name", "sector", "industry_group", "industry", "exchange", "market", "country", "currency",
        "market_cap", "isin", "delisted"]
AUTO = ("Consumer Discretionary", "Automotive", "Automobiles")


def raw_listings() -> pd.DataFrame:
    rows = {
        # Ferrari: home listing + NYSE + German regional + LSE international + OTC-less dupes
        "RACE.MI": ("Ferrari N.V.", *AUTO, "MIL", "Borsa Italiana", "Italy", "EUR", "Large Cap", "NL0011585146", False),
        "RACE": ("Ferrari N.V.", *AUTO, "NYQ", "New York Stock Exchange", "Italy", "USD", "Large Cap", "NL0011585146", False),
        "2FE.DE": ("Ferrari N.V.", *AUTO, "GER", "XETRA", "Italy", "EUR", "Large Cap", "NL0011585146", False),
        "0RDT.IL": ("Ferrari N.V.", *AUTO, "IOB", "London Stock Exchange (OTC)", "Italy", "EUR", "Large Cap", "NL0011585146", False),
        # Toyota: home, ADR (different ISIN), OTC, Brazilian DRN
        "7203.T": ("Toyota Motor Corporation", *AUTO, "JPX", "Tokyo Stock Exchange", "Japan", "JPY", "Mega Cap", "JP3633400001", False),
        "TM": ("Toyota Motor Corporation", *AUTO, "NYQ", "New York Stock Exchange", "Japan", "USD", "Mega Cap", "US8923313071", False),
        "TOYOF": ("Toyota Motor Corporation", *AUTO, "PNK", "OTC Markets", "Japan", "USD", "Mega Cap", "JP3633400001", False),
        "TMCO34.SA": ("TOYOTAMO DRN", *AUTO, "SAO", "B3", "Japan", "BRL", "Large Cap", None, False),
        # US company with Canadian CDR
        "F": ("Ford Motor Company", *AUTO, "NYQ", "New York Stock Exchange", "United States", "USD", "Large Cap", "US3453708600", False),
        "F.TO": ("Ford CDR (CAD Hedged)", *AUTO, "TOR", "Toronto Stock Exchange", "United States", "USD", "Large Cap", None, False),
        # German company: XETRA preferred over Frankfurt
        "BMW.F": ("Bayerische Motoren Werke AG", *AUTO, "FRA", "Frankfurt Stock Exchange", "Germany", "EUR", "Large Cap", "DE0005190003", False),
        "BMW.DE": ("Bayerische Motoren Werke AG", *AUTO, "GER", "XETRA", "Germany", "EUR", "Large Cap", "DE0005190003", False),
        # Foreign company with only a US listing -> kept on the US listing
        "NIO": ("NIO Inc.", *AUTO, "NYQ", "New York Stock Exchange", "China", "USD", "Mid Cap", "US62914V1061", False),
        # Food company, different sector
        "NESN.SW": ("Nestle S.A.", "Consumer Staples", "Food, Drinks & Tobacco", "Food Products", "EBS", "SIX Swiss Exchange", "Switzerland", "CHF", "Mega Cap", "CH0038863350", False),
        # Delisted and unclassified rows are dropped
        "OLD.MI": ("Old Motors", *AUTO, "MIL", "Borsa Italiana", "Italy", "EUR", "Small Cap", "IT0000000001", True),
        "NOCLASS.MI": ("No Class SpA", None, None, None, "MIL", "Borsa Italiana", "Italy", "EUR", "Small Cap", "IT0000000002", False),
    }
    return pd.DataFrame.from_dict(rows, orient="index", columns=COLS)


@pytest.fixture
def universe():
    return Universe.from_raw(raw_listings())


def test_one_row_per_company_on_home_listing(universe):
    assert sorted(universe.companies.index) == ["7203.T", "BMW.DE", "F", "NESN.SW", "NIO", "RACE.MI"]


def test_aliases_map_any_listing_to_primary(universe):
    for alias, primary in [("RACE", "RACE.MI"), ("2FE.DE", "RACE.MI"), ("tm", "7203.T"),
                           ("TOYOF", "7203.T"), ("BMW.F", "BMW.DE"), ("RACE.MI", "RACE.MI")]:
        assert universe.find(alias).name == primary, alias
    assert universe.find("UNKNOWN") is None


def test_regions_assigned(universe):
    c = universe.companies
    assert c.loc["RACE.MI", "region"] == "Europe"
    assert c.loc["F", "region"] == "North America"
    assert c.loc["7203.T", "region"] == "Asia"


@pytest.mark.parametrize("symbol, market, expected", [
    ("AAPL", "NASDAQ Global Select", "United States"),
    ("TOYOF", "OTC Markets", None),
    ("RACE.MI", "Borsa Italiana", "Italy"),
    ("0RDT.IL", "London Stock Exchange (OTC)", None),
    ("0700.HK", "Hong Kong Stock Exchange", "Hong Kong"),
])
def test_listing_country(symbol, market, expected):
    assert listing_country(symbol, market) == expected


@pytest.mark.parametrize("name, expected", [
    ("Toyota Motor Corporation", "toyota motor"),
    ("Toyota Motor Corp.", "toyota motor"),
    ("Toyota Motor ADR/2", "toyota motor"),
    ("Ferrari N.V.", "ferrari"),
    ("Novo Nordisk A/S", "novo nordisk"),
    ("Bayerische Motoren Werke AG Pref", "bayerische motoren werke"),
    ("Mastercard Incorporated Class A", "mastercard"),          # share class is not part of the name
    ("Liberty Media Corporation Series C Liberty Live", "liberty media liberty live"),
    ("Haier Smart Home Co., Ltd. Class D", "haier smart home"),
])
def test_normalize_name(name, expected):
    assert normalize_name(name) == expected


def test_region_of():
    assert region_of("Italy") == "Europe"
    assert region_of("Canada") == "North America"
    assert region_of("South Korea") == "Asia"
    assert region_of("Brazil") == "Other"


def test_filters(universe):
    c = universe.companies
    assert set(filter_classification(c, "industry", "Automobiles").index) == {"7203.T", "BMW.DE", "F", "NIO", "RACE.MI"}
    assert set(filter_classification(c, "sector", "Consumer Staples").index) == {"NESN.SW"}
    assert set(filter_region(c, "Europe").index) == {"BMW.DE", "NESN.SW", "RACE.MI"}
    assert set(filter_region(c, "Same country", "Japan").index) == {"7203.T"}
    assert len(filter_region(c, "Global")) == len(c)
    with pytest.raises(ValueError):
        filter_region(c, "Mars")


def test_size_buckets_with_slack():
    # $18bn-$287bn band, slack 2x -> $9bn-$574bn -> Mid (to $10bn), Large, Mega
    assert size_buckets_for(18e9, 287e9) == ["Mid Cap", "Large Cap", "Mega Cap"]
    assert size_buckets_for(18e9, 287e9, slack=1.0) == ["Large Cap", "Mega Cap"]
    assert size_buckets_for(900e9, 14e12) == ["Mega Cap"]


# --- depositary receipts and cross-listings in third countries (D-053) ---------------------------------

HOTEL = ("Consumer Discretionary", "Hotels & Entertainment", "Hotels, Motels & Cruise Lines")
FIN = ("Financials", "Banking & Investment Services", "Banks")
LUX = ("Consumer Discretionary", "Textiles & Apparel", "Apparel & Luxury Goods")


def cross_listed() -> pd.DataFrame:
    rows = {
        # Renamed company: the Brazilian receipt still carries the OLD name, so only the venue gives it away
        "1179.HK": ("H World Group Limited", *HOTEL, "HKG", "Hong Kong Stock Exchange", "China", "HKD", "Large Cap", "KYG465871120", False),
        "HTHT": ("H World Group Limited", *HOTEL, "NMS", "NASDAQ Global Select", "China", "USD", "Large Cap", "US44332N1063", False),
        "H1TH34.SA": ("Huazhu Group Limited", *HOTEL, "SAO", "B3", "China", "BRL", "Large Cap", None, False),
        "CL4A.F": ("Huazhu Group Limited", *HOTEL, "FRA", "Frankfurt Stock Exchange", "China", "EUR", "Large Cap", None, False),
        # Canadian receipt: its own ISIN, and the name lacks the share class of the US line
        "MA": ("Mastercard Incorporated Class A", *FIN, "NYQ", "New York Stock Exchange", "United States", "USD", "Mega Cap", "US57636Q1040", False),
        "MA.NE": ("Mastercard Incorporated", *FIN, "NEO", "Cboe Canada", "United States", "CAD", "Mega Cap", "CA57637G1054", False),
        "MA.MX": ("Mastercard Incorporated Class A", *FIN, "MEX", "Mexico Stock Exchange", "United States", "MXN", "Mega Cap", "US57636Q1040", False),
        "0R2Z.L": ("Mastercard Incorporated", *FIN, "LSE", "London Stock Exchange (international)", "United States", "USD", "Mega Cap", "US57636Q1040", False),
        # Receipt on a real exchange under a different legal name: same ticker root as the US line
        "XOM": ("Exxon Mobil Corporation", "Energy", "Energy", "Oil & Gas", "NYQ", "New York Stock Exchange", "United States", "USD", "Mega Cap", "US30231G1022", False),
        "XOM.TO": ("ExxonMobil Holdings Corporation", "Energy", "Energy", "Oil & Gas", "TOR", "Toronto Stock Exchange", "United States", "CAD", "Mega Cap", "CA30233X1033", False),
        # Genuine primary listings abroad: must survive
        "1913.HK": ("Prada S.p.A.", *LUX, "HKG", "Hong Kong Stock Exchange", "Italy", "HKD", "Large Cap", "IT0003874101", False),
        "AIR.DE": ("Airbus SE", "Industrials", "Industrial Products", "Aerospace & Defense", "GER", "XETRA", "Netherlands", "EUR", "Large Cap", "NL0000235190", False),
        "ABC.TO": ("Abacus Mining Inc.", "Materials", "Materials", "Metals & Mining", "TOR", "Toronto Stock Exchange", "United States", "CAD", "Micro Cap", None, False),
        # A domestic company on a "cross-listing" venue is untouched
        "PETR4.SA": ("Petroleo Brasileiro S.A.", "Energy", "Energy", "Oil & Gas", "SAO", "B3", "Brazil", "BRL", "Large Cap", "BRPETRACNPR6", False),
        # Two share classes of one company, and its preferred stock
        "GOOG": ("Alphabet Inc. Class C", "Communication Services", "Media", "Internet Media & Services", "NMS", "NASDAQ Global Select", "United States", "USD", "Mega Cap", "US02079K1079", False),
        "GOOGL": ("Alphabet Inc. Class A", "Communication Services", "Media", "Internet Media & Services", "NMS", "NASDAQ Global Select", "United States", "USD", "Mega Cap", "US02079K3059", False),
        "JPM^J": ("J P Morgan Chase & Co Depositary Shares each representing a 1/400th interest in a share of 4.75% Non-Cumulative Preferred Stock Series GG", *FIN, "NYQ", "New York Stock Exchange", "United States", "USD", None, None, False),
        # A US exchange other than NYSE / Nasdaq
        "CBOE": ("Cboe Global Markets Inc", *FIN, "BTS", "Cboe BZX Exchange", "United States", "USD", "Large Cap", "US12503M1080", False),
        "C67.DE": ("Cboe Global Markets Inc", *FIN, "GER", "XETRA", "United States", "EUR", "Large Cap", "US12503M1080", False),
    }
    return pd.DataFrame.from_dict(rows, orient="index", columns=COLS)


def test_third_country_receipts_and_cross_listings_are_dropped():
    u = Universe.from_raw(cross_listed())
    assert sorted(u.companies.index) == ["1179.HK", "1913.HK", "ABC.TO", "AIR.DE", "CBOE", "GOOG", "MA",
                                         "PETR4.SA", "XOM"]


@pytest.mark.parametrize("dropped, why", [
    ("H1TH34.SA", "Brazilian BDR under the company's old name"),
    ("CL4A.F", "foreign share on the Frankfurt floor"),
    ("MA.NE", "Canadian CDR"),
    ("MA.MX", "Mexico SIC"),
    ("0R2Z.L", "LSE international code"),
    ("XOM.TO", "same ticker root and name start as the US listing"),
    ("GOOGL", "second share class of the same company"),
    ("JPM^J", "preferred stock"),
    ("C67.DE", "US company whose home listing is on Cboe BZX"),
])
def test_each_cross_listing_rule(dropped, why):
    assert dropped not in Universe.from_raw(cross_listed()).companies.index, why


def test_primary_listing_abroad_is_kept():
    c = Universe.from_raw(cross_listed()).companies
    assert c.loc["1913.HK", "country"] == "Italy"             # Prada: Italian, listed only in Hong Kong
    assert "ABC.TO" in c.index                                 # US-domiciled, Toronto only: nothing to collapse into
    assert c.loc["PETR4.SA", "listing_country"] == "Brazil"    # domestic company on B3


def test_dropped_listings_still_resolve_to_their_company():
    u = Universe.from_raw(cross_listed())
    assert u.find("MA.NE").name == "MA" and u.find("GOOGL").name == "GOOG"
    assert u.find("0R2Z.L").name == "MA"
    assert list(u.aliases.columns) == ALIAS_COLUMNS
    assert u.aliases.loc["HTHT", "listing_country"] == "United States"
    assert u.aliases.loc["H1TH34.SA", "listing_country"] == "Brazil"


def test_cache_written_by_older_code_is_rebuilt(tmp_path, monkeypatch):
    import comps.peers.universe as U

    u = Universe.from_raw(raw_listings())
    path, aliases_path = tmp_path / "u.parquet", tmp_path / "a.parquet"
    u.companies.to_parquet(path)
    u.aliases[["company_key", "isin"]].to_parquet(aliases_path)          # the old alias layout
    calls = []
    monkeypatch.setattr(U, "_download_raw", lambda: calls.append(1) or raw_listings())
    loaded = U.load_universe(path=path, aliases_path=aliases_path)
    assert calls == [1] and list(loaded.aliases.columns) == ALIAS_COLUMNS
    U.load_universe(path=path, aliases_path=aliases_path)
    assert calls == [1]                                                    # the rebuilt cache is reused
