"""Company lookup by name or ticker (offline, synthetic universe). Rules: comps/peers/search.py, D-056."""

import time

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
        # A micro cap whose NAME is the letters of a large company's ticker root (VOW, ISP)
        "VOW.OL": listing("Vow ASA", "Oslo Bors", "Norway", "Micro Cap"),
        "VOW.DE": listing("Volkswagen AG", "XETRA", "Germany", "Large Cap"),
        "ISP.MI": listing("Intesa Sanpaolo S.p.A.", "Borsa Italiana", "Italy", "Large Cap"),
        "2340.HK": listing("ISP Holdings Limited", "Hong Kong Stock Exchange", "Hong Kong", "Nano Cap"),
        # Eli Lilly: a mega cap whose name starts with a small company's ticker root
        "LLY": listing("Eli Lilly and Company", "New York Stock Exchange", "United States", "Mega Cap"),
        "ELI.BR": listing("Elia Group SA/NV", "Euronext Brussels", "Belgium", "Large Cap"),
        # Class tickers: one row (BRK-A) with BRK-B as another listing; a micro cap with the same root
        "BRK-A": listing("Berkshire Hathaway Inc.", "New York Stock Exchange", "United States", "Mega Cap", "US0846701086"),
        "BRK-B": listing("Berkshire Hathaway Inc.", "New York Stock Exchange", "United States", "Mega Cap", "US0846701086"),
        "BRK.L": listing("Brooks Macdonald Group plc", "London Stock Exchange", "United Kingdom", "Micro Cap"),
        # Bracket qualifiers tell namesakes apart
        "SAN.MC": listing("Banco Santander, S.A.", "Bolsas y Mercados Espanoles", "Spain", "Mega Cap"),
        "SANB4.SA": listing("Banco Santander (Brasil) S.A.", "B3", "Brazil", "Large Cap"),
        "CL": listing("Colgate-Palmolive Company", "New York Stock Exchange", "United States", "Mega Cap"),
        "COLPAL.NS": listing("Colgate-Palmolive (India) Limited", "National Stock Exchange of India", "India", "Mid Cap"),
        # Same short name, different full names; and two companies with exactly the same name
        "CPG.L": listing("Compass Group PLC", "London Stock Exchange", "United Kingdom", "Large Cap"),
        "COMP": listing("Compass, Inc.", "New York Stock Exchange", "United States", "Mid Cap"),
        "TWIN.L": listing("Twin Works Limited", "London Stock Exchange", "United Kingdom", "Large Cap"),
        "TWIN.AS": listing("Twin Works Limited", "Euronext Amsterdam", "Netherlands", "Large Cap"),
        # Numbers: ticker roots without a letter; digits in names; names made only of legal words
        "7203.T": listing("Alpha Industries Co., Ltd.", "Tokyo Stock Exchange", "Japan", "Large Cap"),
        "7203.SR": listing("Beta Foods Company", "Saudi Exchange", "Saudi Arabia", "Mid Cap"),
        "0700.HK": listing("Tencent Holdings Limited", "Hong Kong Stock Exchange", "Hong Kong", "Mega Cap"),
        "SPGI": listing("S&P Global Inc.", "New York Stock Exchange", "United States", "Mega Cap"),
        "S1H.L": listing("Series 1 Holdings Limited", "London Stock Exchange", "United Kingdom", "Nano Cap"),
        "ZHG": listing("Zeta Holdings Group Limited", "NASDAQ Capital Market", "United States", "Small Cap"),
        # Complete names with no word of 2+ letters outside the generic ones
        "012750.KS": listing("S-1 Corporation", "Korea Exchange", "South Korea", "Large Cap"),
        "1U1.DE": listing("1&1 AG", "XETRA", "Germany", "Mid Cap"),
        "VZN.SW": listing("VZ Holding AG", "SIX Swiss Exchange", "Switzerland", "Mid Cap"),
        "PG": listing("The Procter & Gamble Company", "New York Stock Exchange", "United States", "Mega Cap"),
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


# --- a bigger company behind the ticker root is never lost to a small company named like it -------------

@pytest.mark.parametrize("query, small, large", [("VOW", "VOW.OL", "VOW.DE"), ("ISP", "2340.HK", "ISP.MI")])
def test_ticker_root_of_a_larger_company_beats_a_small_namesake(ix, query, small, large):
    r = ix.resolve(query)
    assert r.status == "ambiguous" and r.ticker is None
    assert {small, large} <= {m.symbol for m in r.matches[:2]}                  # both shown, first
    assert "ticker of" in r.reason


def test_full_name_of_the_small_company_still_resolves(ix):
    assert resolved(ix, "Vow ASA") == "VOW.OL"
    assert resolved(ix, "volkswagen") == "VOW.DE"


def test_smaller_ticker_match_is_only_an_alternative(ix):
    r = ix.resolve("ELI")                         # Eli Lilly (mega cap) starts with it; ELI.BR is smaller
    assert (r.status, r.ticker) == ("resolved", "LLY")
    assert "ELI.BR" in [m.symbol for m in r.alternatives]


# --- numbers and generic words never resolve by name ---------------------------------------------------

@pytest.mark.parametrize("query", ["1", "2", "10", "100", "007", "holdings", "group", "s.a.", "series 1", "Holdings Group"])
def test_digits_and_generic_words_resolve_to_nothing(ix, query):
    r = ix.resolve(query)
    assert r.status == "none" and r.ticker is None and not r.matches


def test_search_tokens_never_keep_digit_words():
    assert search_tokens("Navne-Aktier DK 10") == ["navne", "aktier", "dk"]
    assert search_tokens("Series 1 Holdings Limited") == ["series", "holdings", "limited"]   # only generic words: kept
    assert search_tokens("1 2 3") == []


def test_a_number_alone_is_a_ticker_root_or_nothing(ix):
    r = ix.resolve("0700")
    assert (r.status, r.ticker) == ("resolved", "0700.HK") and "without its exchange suffix" in r.reason
    r = ix.resolve("7203")                        # Tokyo and Riyadh both have a 7203
    assert r.status == "ambiguous" and {m.symbol for m in r.matches} == {"7203.T", "7203.SR"}
    assert ix.resolve("9999").status == "none"    # never passed on to the data provider as an unknown ticker


def test_digit_words_in_a_query_are_ignored_but_never_run(ix):
    r = ix.resolve("twin works 500")
    assert r.status == "ambiguous" and {m.symbol for m in r.matches} == {"TWIN.L", "TWIN.AS"}
    assert "Numbers are ignored" in r.reason
    assert ix.resolve("S&P 500").status != "resolved"


@pytest.mark.parametrize("query, ticker", [
    ("S-1 Corporation", "012750.KS"), ("s-1 corporation", "012750.KS"), ("1&1 AG", "1U1.DE"),
    ("VZ Holding AG", "VZN.SW"), ("vz holding ag", "VZN.SW"),
])
def test_a_complete_name_resolves_even_without_a_distinctive_word(ix, query, ticker):
    assert resolved(ix, query) == ticker


def test_generic_parts_of_those_names_still_resolve_to_nothing(ix):
    for q in ("VZ Holding", "ag", "corporation"):
        assert ix.resolve(q).status != "resolved", q


def test_initials_without_an_exact_name_are_none_not_a_junk_list(ix):
    r = ix.resolve("P&G")
    assert r.status == "none" and not r.matches
    assert resolved(ix, "PG") == "PG"             # the ticker itself is unaffected
    assert resolved(ix, "at&t") == "T"            # initials spelled as the exact name still work


# --- words in brackets -------------------------------------------------------------------------------

@pytest.mark.parametrize("query, ticker", [
    ("nestle malaysia", "4707.KL"), ("Nestlé (Malaysia) Berhad", "4707.KL"), ("nestle (malaysia)", "4707.KL"),
    ("Banco Santander (Brasil) S.A.", "SANB4.SA"), ("santander brasil", "SANB4.SA"),
    ("Colgate-Palmolive (India) Limited", "COLPAL.NS"), ("colgate india", "COLPAL.NS"),
    ("santander", "SAN.MC"), ("colgate palmolive", "CL"), ("Banco Santander, S.A.", "SAN.MC"),
])
def test_bracket_words_are_matchable_and_full_names_resolve_to_their_company(ix, query, ticker):
    assert resolved(ix, query) == ticker


def test_short_name_still_means_the_larger_company_with_the_namesake_listed(ix):
    r = ix.resolve("nestle")
    assert (r.status, r.ticker) == ("resolved", "NESN.SW") and "4707.KL" in [m.symbol for m in r.alternatives]


def test_a_bracket_word_alone_is_not_a_match(ix):
    assert ix.resolve("malaysia").status == "none"


def test_complete_name_beats_a_larger_namesake_of_the_short_name(ix):
    assert resolved(ix, "Compass, Inc.") == "COMP"
    assert resolved(ix, "Compass Group PLC") == "CPG.L"
    assert resolved(ix, "compass") == "CPG.L"                                    # short name: the larger one


def test_two_companies_with_exactly_the_same_name_are_listed(ix):
    for q in ("Twin Works Limited", "twin works"):
        r = ix.resolve(q)
        assert r.status == "ambiguous" and {m.symbol for m in r.matches} == {"TWIN.L", "TWIN.AS"}


# --- class tickers -----------------------------------------------------------------------------------

@pytest.mark.parametrize("query, ticker", [
    ("BRK.B", "BRK-B"), ("BRK B", "BRK-B"), ("brk-b", "BRK-B"), ("brk b", "BRK-B"), ("BRK.A", "BRK-A"),
])
def test_class_tickers_resolve_to_the_companys_row(ix, query, ticker):
    r = ix.resolve(query)
    assert (r.status, r.ticker) == ("resolved", ticker)
    assert r.match.name == "Berkshire Hathaway Inc." and r.match.company_key == ix.resolve("BRK-A").match.company_key
    if query.upper() != ticker:
        assert "class ticker" in r.reason and ticker in r.reason                # says how it was read


def test_ticker_root_is_split_on_dash_and_dot(ix):
    r = ix.resolve("BRK")                         # never silently the micro cap Brooks Macdonald (BRK.L)
    assert r.status == "resolved" and r.ticker == "BRK-A" and "BRK.L" in [m.symbol for m in r.alternatives]


# --- decoration around a ticker ------------------------------------------------------------------------

@pytest.mark.parametrize("query", ["$AAPL", "AAPL,", "NASDAQ:AAPL", " $aapl; ", "NASDAQ: AAPL"])
def test_decoration_around_a_ticker_is_stripped_and_said(ix, query):
    r = ix.resolve(query)
    assert (r.status, r.ticker) == ("resolved", "AAPL") and "read as AAPL" in r.reason


def test_two_tickers_in_one_query_are_not_guessed(ix):
    assert ix.resolve("RACE.MI RMS.PA").status == "none"


# --- typos ---------------------------------------------------------------------------------------------

def test_misspelled_legal_word_does_not_kill_the_typo_match(ix):
    r = ix.resolve("microsft corportion")
    assert r.status == "ambiguous" and r.ticker is None
    assert r.matches[0].symbol == "MSFT" and r.matches[0].tier == TIER_TYPO


# --- bounded cost -----------------------------------------------------------------------------------------

def test_long_pasted_text_returns_quickly_and_never_resolves(ix):
    gibberish = " ".join("qzxwvbnmkj" + "abcdefghij"[i % 10] for i in range(200))
    sentence = "please compare the trading multiples of european luxury goods companies like hermes and ferrari " * 3
    t0 = time.perf_counter()
    results = [ix.resolve(q) for q in (gibberish, sentence, "ferrari " * 40, "x" * 5000, "nestle " + "a" * 400)]
    assert time.perf_counter() - t0 < 1.0
    assert all(r.status in ("none", "ambiguous") and r.ticker is None for r in results)


def test_typo_scan_is_memoised_and_limited_to_nearby_lengths(ix):
    ix._typo_cache.clear()
    first = ix._near_words("ferari")
    assert first == ("ferrari",) and "ferari" in ix._typo_cache
    assert ix._near_words("ferari") is first                                    # served from the memo
    assert all(abs(len(v) - 6) <= 1 for v in first)


# --- suggestions: the options of the search box -----------------------------------------------------------

def test_suggestions_label_format_and_ticker(ix):
    out = ix.suggestions()
    assert out["Apple Inc. (AAPL)"] == "AAPL" and out["Ferrari N.V. (RACE.MI)"] == "RACE.MI"
    assert out["Nestlé S.A. (NESN.SW)"] == "NESN.SW"                    # the company's own name, accents kept
    by_symbol = dict(zip(ix.symbols, ix.names))
    for label, ticker in out.items():
        assert label == f"{by_symbol[ticker]} ({ticker})"               # "Company name (TICKER)" -> TICKER
    assert len(out) == len(ix.symbols)                                  # a small universe is returned whole
    assert len(set(out.values())) == len(out)


def test_suggestions_respect_the_limit(ix):
    assert len(ix.suggestions(limit=5)) == 5
    assert len(ix.suggestions(limit=0)) == 0
    assert len(ix.suggestions(limit=10_000)) == len(ix.symbols)
    assert list(ix.suggestions(limit=5)) == list(ix.suggestions())[:5]  # the limit cuts the same ordered list


def test_suggestions_put_the_largest_size_bucket_first_then_alphabetical(ix):
    from comps.peers.search import _SIZE_RANK

    out = ix.suggestions()
    size_of = dict(zip(ix.symbols, ix.sizes))
    name_of = dict(zip(ix.symbols, ix.names))
    ranks = [_SIZE_RANK.get(size_of[t] or "", -1) for t in out.values()]
    assert ranks == sorted(ranks, reverse=True)                         # mega caps, then large, mid, small, ...
    assert size_of[next(iter(out.values()))] == "Mega Cap" and ranks[0] > ranks[-1]
    for rank in set(ranks):                                             # alphabetical inside a bucket
        names = [name_of[t].lower() for t in out.values() if _SIZE_RANK.get(size_of[t] or "", -1) == rank]
        assert names == sorted(names)
    assert list(out.values())[:2] == ["AMZN", "AAPL"]                   # "Amazon.com, Inc." before "Apple Inc."


def test_a_limited_list_keeps_the_biggest_companies_and_drops_the_smallest(ix):
    size_of = dict(zip(ix.symbols, ix.sizes))
    top = set(ix.suggestions(limit=8).values())
    assert {size_of[t] for t in top} == {"Mega Cap"}                    # this index has 13 mega caps
    assert "2340.HK" not in top and "VOW.OL" not in top                  # a nano and a micro cap
    assert {"AAPL", "7203.T"} <= set(ix.suggestions(limit=15).values())  # a large cap enters once the mega caps are in
