"""Universe cleaning: one primary listing per company, filters (offline, synthetic data)."""

import pandas as pd
import pytest

from comps.peers.universe import (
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
