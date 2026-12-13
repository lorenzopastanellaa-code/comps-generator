"""Global equity universe: one primary listing per company, with GICS-style classification.

Source: ``financedatabase`` (~97k listings). Raw data has the same company many times
(Toyota: Tokyo, NYSE ADR, OTC, Frankfurt, Munich, Vienna, Mexico, ...). For comps we need
ONE row per company, on its primary (home-market) listing, because:
  * duplicates would count the same company several times in the peer statistics;
  * the home listing has the deepest liquidity and the "true" share price.

Dedup rules (see DECISIONS.md D-018):
  1. Drop OTC listings and secondary venues (German regional exchanges, LSE international board, ...).
  2. Rank remaining listings: home-country listing > major US listing (NYSE/Nasdaq) > other.
  3. Collapse listings sharing an ISIN, then listings sharing a normalized name + country
     (catches ADRs, which have their own ISIN).

The cleaned universe is cached as parquet in ./cache/ (refreshed every 30 days).
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pandas as pd

from comps.data.cache import PROJECT_ROOT

UNIVERSE_PATH = PROJECT_ROOT / "cache" / "universe.parquet"
ALIASES_PATH = PROJECT_ROOT / "cache" / "universe_aliases.parquet"
UNIVERSE_TTL = timedelta(days=30)

# --------------------------------------------------------------------------------------------
# Geography
# --------------------------------------------------------------------------------------------

# Yahoo ticker suffix -> country of the exchange.
SUFFIX_COUNTRY: dict[str, str] = {
    "MI": "Italy", "T": "Japan", "SW": "Switzerland", "L": "United Kingdom", "DE": "Germany",
    "F": "Germany", "PA": "France", "AS": "Netherlands", "BR": "Belgium", "MC": "Spain",
    "LS": "Portugal", "ST": "Sweden", "CO": "Denmark", "OL": "Norway", "HE": "Finland",
    "IR": "Ireland", "VI": "Austria", "WA": "Poland", "AT": "Greece", "PR": "Czech Republic",
    "BD": "Hungary", "IC": "Iceland", "HK": "Hong Kong", "SS": "China", "SZ": "China",
    "KS": "South Korea", "KQ": "South Korea", "TW": "Taiwan", "TWO": "Taiwan", "NS": "India",
    "BO": "India", "AX": "Australia", "NZ": "New Zealand", "SI": "Singapore", "KL": "Malaysia",
    "BK": "Thailand", "JK": "Indonesia", "PS": "Philippines", "VN": "Vietnam", "TO": "Canada",
    "V": "Canada", "NE": "Canada", "CN": "Canada", "SA": "Brazil", "MX": "Mexico",
    "BA": "Argentina", "SN": "Chile", "LIM": "Peru", "JO": "South Africa", "TA": "Israel",
    "SR": "Saudi Arabia", "QA": "Qatar", "AE": "United Arab Emirates", "IS": "Turkey",
    "CA": "Egypt", "KW": "Kuwait",
    # Secondary German venues: only valid as a home listing (never chosen if .DE exists)
    "BE": "Germany", "DU": "Germany", "HM": "Germany", "HA": "Germany", "MU": "Germany",
    "SG": "Germany",
}

# Never used: international order books / alternative venues.
EXCLUDED_SUFFIXES = {"IL", "TI", "XC", "XD", "NX"}

# Preferred listing order within a country (lower = better).
SUFFIX_RANK: dict[str, int] = {
    "DE": 0, "F": 1, "BE": 5, "DU": 5, "HM": 5, "HA": 5, "MU": 5, "SG": 5,
    "NS": 0, "BO": 1,
    "TO": 0, "V": 1, "NE": 2, "CN": 3,
    "HK": 0, "SS": 1, "SZ": 1,
    "KS": 0, "KQ": 1, "TW": 0, "TWO": 1,
}

US_MAJOR_MARKETS = ("NASDAQ", "New York Stock Exchange", "NYSE", "American")

# Countries treated as one home market for listing purposes.
HOME_EQUIVALENTS: dict[str, str] = {
    "Hong Kong": "China", "Macau": "China",
    "Jersey": "United Kingdom", "Guernsey": "United Kingdom", "Isle of Man": "United Kingdom",
}

REGIONS: dict[str, set[str]] = {
    "Europe": {
        "Austria", "Belgium", "Bulgaria", "Croatia", "Cyprus", "Czech Republic", "Denmark",
        "Estonia", "Finland", "France", "Germany", "Greece", "Guernsey", "Hungary", "Iceland",
        "Ireland", "Isle of Man", "Italy", "Jersey", "Latvia", "Liechtenstein", "Lithuania",
        "Luxembourg", "Malta", "Monaco", "Netherlands", "Norway", "Poland", "Portugal",
        "Romania", "Slovakia", "Slovenia", "Spain", "Sweden", "Switzerland", "United Kingdom",
        "Gibraltar", "Faroe Islands",
    },
    "North America": {"United States", "Canada", "Bermuda"},
    "Asia": {
        "Japan", "China", "Hong Kong", "Macau", "Taiwan", "South Korea", "India", "Singapore",
        "Malaysia", "Thailand", "Indonesia", "Philippines", "Vietnam", "Pakistan", "Bangladesh",
        "Sri Lanka", "Kazakhstan", "Mongolia",
    },
}
REGION_CHOICES = ("Global", "Europe", "North America", "Asia", "Same country")


def region_of(country: str | None) -> str:
    for region, countries in REGIONS.items():
        if country in countries:
            return region
    return "Other"


def suffix_of(symbol: str) -> str | None:
    return symbol.rsplit(".", 1)[1].upper() if "." in symbol else None


def listing_country(symbol: str, market: str | None) -> str | None:
    """Country of the exchange a symbol trades on (None = OTC / unknown venue)."""
    suffix = suffix_of(symbol)
    if suffix is None:
        if market and any(m in market for m in US_MAJOR_MARKETS):
            return "United States"
        return None  # OTC Markets etc.
    if suffix in EXCLUDED_SUFFIXES:
        return None
    return SUFFIX_COUNTRY.get(suffix)


def _home(country: str | None) -> str | None:
    return HOME_EQUIVALENTS.get(country, country) if country else None


# --------------------------------------------------------------------------------------------
# Names
# --------------------------------------------------------------------------------------------

_LEGAL_TOKENS = {
    "inc", "incorporated", "corp", "corporation", "co", "company", "ltd", "limited", "plc", "ag",
    "sa", "se", "nv", "spa", "ab", "asa", "oyj", "as", "kk", "holdings", "holding", "group", "the",
    "adr", "ads", "gdr", "cdr", "drn", "sponsored", "unsponsored", "reg", "regs", "class", "cl",
    "ordinary", "shares", "share", "pref", "pfd", "preferred", "vz", "and", "bv", "gmbh", "kgaa",
    "pjsc", "tbk", "bhd", "berhad", "pcl", "sab", "cv", "hedged", "cad",
}
_NOT_COMMON = re.compile(r"\b(?:pref|pfd|preferred|adr|ads|gdr|cdr|drn|warrant|rights?|units?)\b", re.I)


def normalize_name(name: str | None) -> str:
    """'Toyota Motor Corp.' / 'Toyota Motor ADR/2' -> 'toyota motor'."""
    if not name:
        return ""
    s = name.lower().replace(".", "").replace("a/s", "as")
    s = re.sub(r"\(.*?\)", " ", s)
    tokens = re.split(r"[^a-z0-9]+", s)
    return " ".join(t for t in tokens if t and not t.isdigit() and t not in _LEGAL_TOKENS)


# --------------------------------------------------------------------------------------------
# Build / load
# --------------------------------------------------------------------------------------------

MARKET_CAP_ORDER = ["Nano Cap", "Micro Cap", "Small Cap", "Mid Cap", "Large Cap", "Mega Cap"]
# financedatabase size buckets in USD (lower, upper)
MARKET_CAP_BUCKETS_USD: dict[str, tuple[float, float]] = {
    "Nano Cap": (0, 50e6),
    "Micro Cap": (50e6, 300e6),
    "Small Cap": (300e6, 2e9),
    "Mid Cap": (2e9, 10e9),
    "Large Cap": (10e9, 200e9),
    "Mega Cap": (200e9, float("inf")),
}

UNIVERSE_COLUMNS = [
    "name", "country", "region", "sector", "industry_group", "industry", "currency", "exchange",
    "market", "market_cap_category", "isin", "listing_country", "company_key",
]


def build_aliases(raw: pd.DataFrame) -> pd.DataFrame:
    """Every raw listing -> company key + ISIN, so any ticker (RACE, TM, 2FE.DE) finds its company."""
    df = raw.dropna(subset=["name", "country"])
    out = pd.DataFrame(
        {"company_key": df["name"].map(normalize_name) + "|" + df["country"].map(_home), "isin": df["isin"]},
        index=df.index.astype(str),
    )
    out.index.name = "symbol"
    return out


def build_universe(raw: pd.DataFrame) -> pd.DataFrame:
    """Clean the raw financedatabase table into one primary listing per company."""
    df = raw.copy()
    df.index = df.index.astype(str)
    df.index.name = "symbol"
    if "delisted" in df:
        df = df[~df["delisted"].fillna(False).astype(bool)]
    df = df.dropna(subset=["name", "sector", "industry", "country"])

    df["listing_country"] = [listing_country(s, m) for s, m in zip(df.index, df["market"])]
    df = df[df["listing_country"].notna()]                           # drop OTC / alt venues

    home = df["country"].map(_home)
    is_home = df["listing_country"].map(_home) == home
    is_us = df["listing_country"] == "United States"
    df["_priority"] = (~is_home).astype(int) * (1 + (~is_us).astype(int))  # 0 home, 1 US, 2 other
    df["_suffix_rank"] = [SUFFIX_RANK.get(suffix_of(s) or "", 0) for s in df.index]
    df["_not_common"] = df["name"].str.contains(_NOT_COMMON).astype(int)
    # Depositary receipts on a third-country venue (Ford CDR in Toronto, Toyota DRN in Sao Paulo)
    df = df[~((df["_priority"] == 2) & (df["_not_common"] == 1))]
    df["_cap_rank"] = -df["market_cap"].map({c: i for i, c in enumerate(MARKET_CAP_ORDER)}).fillna(-1)
    df["_len"] = df.index.str.len()
    df["company_key"] = df["name"].map(normalize_name) + "|" + home

    df = df.sort_values(["_priority", "_not_common", "_suffix_rank", "_cap_rank", "_len"], kind="stable")
    with_isin = df[df["isin"].notna()].drop_duplicates("isin")
    df = pd.concat([with_isin, df[df["isin"].isna()]]).sort_values(
        ["_priority", "_not_common", "_suffix_rank", "_cap_rank", "_len"], kind="stable"
    )
    df = df.drop_duplicates("company_key")

    df["region"] = df["country"].map(region_of)
    df = df.rename(columns={"market_cap": "market_cap_category"})
    return df[UNIVERSE_COLUMNS].sort_index()


def _download_raw() -> pd.DataFrame:
    import financedatabase as fd

    return fd.Equities().select()


class Universe:
    """Cleaned universe (one row per company) + alias table (every listing -> company)."""

    def __init__(self, companies: pd.DataFrame, aliases: pd.DataFrame):
        self.companies = companies
        self.aliases = aliases

    @classmethod
    def from_raw(cls, raw: pd.DataFrame) -> "Universe":
        return cls(build_universe(raw), build_aliases(raw))

    def find(self, ticker: str) -> pd.Series | None:
        """Universe row for a ticker; a secondary listing (RACE, 2FE.DE, TM) maps to the primary one."""
        t = ticker.strip().upper()
        if t in self.companies.index:
            return self.companies.loc[t]
        if t in self.aliases.index:
            alias = self.aliases.loc[t]
            if isinstance(alias, pd.DataFrame):
                alias = alias.iloc[0]
            match = self.companies[self.companies["company_key"] == alias["company_key"]]
            if match.empty and pd.notna(alias["isin"]):
                match = self.companies[self.companies["isin"] == alias["isin"]]
            if not match.empty:
                return match.iloc[0]
        return None


def load_universe(refresh: bool = False, path: Path = UNIVERSE_PATH, aliases_path: Path = ALIASES_PATH) -> Universe:
    """Cleaned universe, from the parquet cache if fresh, else rebuilt from financedatabase."""
    if not refresh and path.exists() and aliases_path.exists():
        age = datetime.now(timezone.utc) - datetime.fromtimestamp(path.stat().st_mtime, timezone.utc)
        if age < UNIVERSE_TTL:
            return Universe(pd.read_parquet(path), pd.read_parquet(aliases_path))
    universe = Universe.from_raw(_download_raw())
    path.parent.mkdir(parents=True, exist_ok=True)
    universe.companies.to_parquet(path)
    universe.aliases.to_parquet(aliases_path)
    return universe


# --------------------------------------------------------------------------------------------
# Filters (pure functions on the universe DataFrame)
# --------------------------------------------------------------------------------------------

def filter_classification(universe: pd.DataFrame, level: str, value: str) -> pd.DataFrame:
    """level: 'industry' | 'industry_group' | 'sector'."""
    return universe[universe[level] == value]


def filter_region(universe: pd.DataFrame, region: str, target_country: str | None = None) -> pd.DataFrame:
    if region == "Global":
        return universe
    if region == "Same country":
        return universe[universe["country"] == target_country]
    if region not in REGIONS:
        raise ValueError(f"Unknown region {region!r}; choose from {REGION_CHOICES}")
    return universe[universe["region"] == region]


def size_buckets_for(low_usd: float, high_usd: float, slack: float = 2.0) -> list[str]:
    """financedatabase size buckets that overlap [low/slack, high*slack].

    The buckets are a cheap, possibly stale, pre-filter; the exact size band is applied later on
    live market caps. The slack keeps companies whose bucket label is out of date.
    """
    lo, hi = low_usd / slack, high_usd * slack
    return [b for b, (b_lo, b_hi) in MARKET_CAP_BUCKETS_USD.items() if b_lo < hi and b_hi > lo]
