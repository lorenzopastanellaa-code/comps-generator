"""Company lookup by name or ticker (offline, synthetic universe). Rules: comps/peers/search.py, D-056."""

import pandas as pd
import pytest

from comps.peers.search import (
    TIER_EXACT,
    TIER_PREFIX,
    TIER_TICKER,
    TIER_TYPO,
    NameIndex,
    edit_distance_within,
    fold,
    format_matches,
    search_tokens,
    typo_budget,
)
from comps.peers.universe import Universe

COLS = ["name", "sector", "industry_group", "industry", "exchange", "market", "country", "currency",
        "market_cap", "isin", "delisted"]
S = ("Consumer Discretionary", "Automotive", "Automobiles")


def listing(name, market, country, cap, isin=None):
    return (name, *S, "X", market, country, "USD", cap, isin, False)


def make_index() -> NameIndex:
    rows = {
        # Ferrari: Milan (home) + NYSE, and a smaller company with the same normalized name
        "RACE.MI": listing("Ferrari N.V.", "Borsa Italiana", "Italy", "Large Cap", "NL0011585146"),
        "RACE": listing("Ferrari N.V.", "New York Stock Exchange", "Italy", "Large Cap", "NL0011585146"),
        "FERGR.AS": listing("Ferrari Group PLC", "Euronext Amsterdam", "United Kingdom", "Small Cap"),
        "FERR.BA": listing("Ferrum S.A.", "Bolsas y Mercados Argentinos", "Argentina", "Small Cap"),
        # Accents and legal suffixes
        "NESN.SW": listing("Nestlé S.A.", "SIX Swiss Exchange", "Switzerland", "Mega Cap"),
        "4707.KL": listing("Nestlé (Malaysia) Berhad", "Bursa Malaysia", "Malaysia", "Mid Cap"),
        "NESTLEIND.NS": listing("Nestle India Limited", "National Stock Exchange of India", "India", "Large Cap"),
        "NESTE.HE": listing("Neste Oyj", "Nasdaq Helsinki", "Finland", "Large Cap"),
        "RMS.PA": listing("Hermès International Société en commandite par actions", "Euronext Paris", "France", "Large Cap"),
        "FHI": listing("Federated Hermes, Inc.", "New York Stock Exchange", "United States", "Mid Cap"),
        "MC.PA": listing("LVMH Moët Hennessy - Louis Vuitton, Société Européenne", "Euronext Paris", "France", "Mega Cap"),
        "MC": listing("Moelis & Company", "New York Stock Exchange", "United States", "Mid Cap"),
        "OR.PA": listing("L'Oréal S.A.", "Euronext Paris", "France", "Mega Cap"),
        "AMZN": listing("Amazon.com, Inc.", "NASDAQ Global Select", "United States", "Mega Cap"),
        "KO": listing("The Coca-Cola Company", "New York Stock Exchange", "United States", "Mega Cap"),
        "T": listing("AT&T Inc.", "New York Stock Exchange", "United States", "Large Cap"),
        "AAPL": listing("Apple Inc.", "NASDAQ Global Select", "United States", "Mega Cap"),
        "APLE": listing("Apple Hospitality REIT, Inc.", "New York Stock Exchange", "United States", "Mid Cap"),
        # Same-size namesakes: a real ambiguity
        "8015.T": listing("Toyota Tsusho Corp.", "Tokyo Stock Exchange", "Japan", "Large Cap"),
        "6201.T": listing("Toyota Industries Corporation", "Tokyo Stock Exchange", "Japan", "Large Cap"),
        # A word that is a small company's ticker and a large company's name
        "FORD": listing("Forward Industries, Inc.", "NASDAQ Capital Market", "United States", "Micro Cap"),
        "F": listing("Ford Motor Company", "New York Stock Exchange", "United States", "Large Cap"),
        # The name starts with the word for a smaller company, contains it for a larger one
        "PAH3.DE": listing("Porsche Automobil Holding SE", "XETRA", "Germany", "Mid Cap"),
        "P911.DE": listing("Dr. Ing. h.c. F. Porsche AG", "XETRA", "Germany", "Large Cap"),
        "MSFT": listing("Microsoft Corporation", "NASDAQ Global Select", "United States", "Mega Cap"),
        "ULVR.L": listing("Unilever PLC", "London Stock Exchange (international)", "United Kingdom", "Large Cap", "GB00B10RZP78"),
        "UL": listing("Unilever PLC", "New York Stock Exchange", "United Kingdom", "Large Cap", "US9047677045"),
    }
    return NameIndex(Universe.from_raw(pd.DataFrame.from_dict(rows, orient="index", columns=COLS)))


@pytest.fixture(scope="module")
def ix():
    return make_index()


def resolved(ix, query):
    r = ix.resolve(query)
    assert r.status == "resolved", (query, r.status, r.reason)
    return r.ticker


# --- normalization ------------------------------------------------------------------------------

@pytest.mark.parametrize("text, expected", [
    ("Hermès", "hermes"), ("Nestlé S.A.", "nestle s.a."), ("Moët", "moet"), ("Børs", "bors"), (None, ""),
])
def test_fold_removes_case_and_accents(text, expected):
    assert fold(text) == expected


@pytest.mark.parametrize("name, tokens", [
    ("Nestlé S.A.", ["nestle"]),
    ("L'Oréal S.A.", ["loreal"]),
    ("Amazon.com, Inc.", ["amazon"]),
    ("AT&T Inc.", ["at", "t"]),
    ("The Coca-Cola Company", ["coca", "cola"]),
    ("Alphabet Inc. Class A", ["alphabet"]),
    ("The Group", ["the", "group"]),              # only legal words: kept, so the name is still findable
])
def test_search_tokens_drop_legal_suffixes(name, tokens):
    assert search_tokens(name) == tokens


@pytest.mark.parametrize("a, b, k, ok", [
    ("ferari", "ferrari", 1, True),               # a letter missing
    ("nesle", "nestle", 1, True),
    ("microsfot", "microsoft", 1, True),          # two neighbouring letters swapped
    ("nestle", "neste", 1, True),
    ("ferrari", "ferrovial", 2, False),
    ("apple", "amazon", 2, False),
    ("abc", "abc", 0, True),
])
def test_edit_distance_within(a, b, k, ok):
    assert edit_distance_within(a, b, k) is ok


def test_typo_budget_grows_with_word_length():
    assert [typo_budget(w) for w in ("ford", "ferar", "ferrari", "microsoft", "volkswagen")] == [0, 1, 1, 2, 2]


# --- ticker passthrough: tickers keep working exactly as before ----------------------------------------

@pytest.mark.parametrize("query, ticker", [
    ("RACE.MI", "RACE.MI"), ("race.mi", "RACE.MI"),
    ("RACE", "RACE"),                             # the NYSE listing stays the NYSE listing
    ("aapl", "AAPL"), ("T", "T"), ("mc", "MC"),   # MC is Moelis, even though LVMH trades as MC.PA
    ("ZZZZ", "ZZZZ"), ("ZZ.MI", "ZZ.MI"), ("0700.HK", "0700.HK"),     # unknown tickers are passed on
])
def test_ticker_passthrough(ix, query, ticker):
    r = ix.resolve(query)
    assert (r.status, r.ticker) == ("resolved", ticker)


def test_ticker_match_shows_the_listing_typed_then_the_primary(ix):
    r = ix.resolve("RACE")
    assert [(m.symbol, m.primary, m.tier) for m in r.matches[:2]] == [("RACE", False, TIER_TICKER),
                                                                    ("RACE.MI", True, TIER_TICKER)]
    assert r.match.label == "Ferrari N.V. — RACE · New York Stock Exchange (US listing) · Italy · large cap"


def test_unknown_plain_word_is_not_passed_on_as_a_ticker(ix):
    r = ix.resolve("google")
    assert r.status == "none" and "official name" in r.reason
    assert ix.resolve("").status == "none" and ix.resolve("   ").status == "none"


# --- names: accents, suffixes, exact and prefix matches ------------------------------------------------

@pytest.mark.parametrize("query, ticker", [
    ("nestle", "NESN.SW"), ("Nestlé", "NESN.SW"), ("NESTLE SA", "NESN.SW"),
    ("hermes", "RMS.PA"), ("Hermès", "RMS.PA"), ("hermes international", "RMS.PA"),
    ("LVMH", "MC.PA"), ("lvmh", "MC.PA"), ("louis vuitton", "MC.PA"), ("moet hennessy", "MC.PA"),
    ("ferrari", "RACE.MI"), ("Ferrari N.V.", "RACE.MI"),
    ("l'oreal", "OR.PA"), ("loreal", "OR.PA"), ("L'Oréal", "OR.PA"),
    ("amazon", "AMZN"), ("coca cola", "KO"), ("coca-cola", "KO"), ("cocacola", "KO"), ("at&t", "T"),
    ("apple", "AAPL"), ("unilever", "ULVR.L"), ("microsoft corp", "MSFT"),
])
def test_name_resolves_to_the_primary_listing(ix, query, ticker):
    assert resolved(ix, query) == ticker


def test_ticker_without_exchange_suffix(ix):
    assert resolved(ix, "NESN") == "NESN.SW"
    assert resolved(ix, "ulvr") == "ULVR.L"


def test_ranking_exact_then_prefix_then_larger_then_primary_listing(ix):
    r = ix.resolve("ferrari")
    assert [m.symbol for m in r.matches] == ["RACE.MI", "RACE", "FERGR.AS"]       # primary before the US line
    assert [m.tier for m in r.matches] == [TIER_EXACT] * 3
    assert r.match.label == "Ferrari N.V. — RACE.MI · Borsa Italiana · Italy · large cap"
    assert [m.symbol for m in r.alternatives] == ["FERGR.AS"]                     # shown, never hidden

    r = ix.resolve("nestle")
    assert [m.symbol for m in r.matches] == ["NESN.SW", "4707.KL", "NESTLEIND.NS"]
    assert [m.tier for m in r.matches] == [TIER_EXACT, TIER_EXACT, TIER_PREFIX]   # exact before prefix ...
    assert r.matches[0].size == "Mega Cap"                                        # ... larger first inside a tier


def test_label_format(ix):
    m = ix.resolve("unilever").matches
    assert m[0].label == "Unilever PLC — ULVR.L · London Stock Exchange · United Kingdom · large cap"
    assert m[1].label == "Unilever PLC — UL · New York Stock Exchange (US listing) · United Kingdom · large cap"
    assert format_matches(m[:2]).splitlines()[0].startswith("   1. Unilever PLC — ULVR.L")


# --- ambiguity: never a silent guess ------------------------------------------------------------------

def test_namesakes_of_similar_size_are_listed_not_guessed(ix):
    r = ix.resolve("toyota")
    assert r.status == "ambiguous" and r.ticker is None
    assert {m.symbol for m in r.matches} == {"8015.T", "6201.T"}


def test_word_that_is_a_small_ticker_and_a_large_company_name(ix):
    r = ix.resolve("ford")
    assert r.status == "ambiguous" and "ticker of Forward Industries" in r.reason and "Ford Motor" in r.reason
    assert [m.symbol for m in r.matches[:2]] == ["FORD", "F"]
    assert resolved(ix, "F") == "F"                                               # the real ticker is unaffected


def test_larger_company_with_the_word_inside_its_name(ix):
    r = ix.resolve("porsche")
    assert r.status == "ambiguous"
    assert [m.symbol for m in r.matches] == ["PAH3.DE", "P911.DE"]


def test_partial_word_is_a_suggestion_only(ix):
    r = ix.resolve("micros")
    assert r.status == "ambiguous" and r.matches[0].symbol == "MSFT" and "Did you mean" in r.reason
    r = ix.resolve("ferr")                        # a small ticker without its suffix AND the start of "Ferrari"
    assert r.status == "ambiguous" and {"FERR.BA", "RACE.MI"} <= {m.symbol for m in r.matches}


# --- typos ----------------------------------------------------------------------------------------

@pytest.mark.parametrize("query, first", [
    ("ferari", "RACE.MI"), ("microsfot", "MSFT"), ("nesle", "NESN.SW"), ("unilver", "ULVR.L"),
])
def test_small_typos_are_suggested_never_run(ix, query, first):
    r = ix.resolve(query)
    assert r.status == "ambiguous" and r.ticker is None
    assert r.matches[0].symbol == first and r.matches[0].tier == TIER_TYPO


def test_typo_search_does_not_override_a_correct_spelling(ix):
    r = ix.resolve("neste")                       # one letter from "nestle", but it is a company
    assert (r.status, r.ticker) == ("resolved", "NESTE.HE")
    assert all(m.tier != TIER_TYPO for m in r.matches)


def test_search_limit_and_speed(ix):
    assert len(ix.search("a", limit=3)) <= 3
    assert ix.search("apple hospitality")[0].symbol == "APLE"
