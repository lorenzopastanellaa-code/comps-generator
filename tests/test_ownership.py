"""Ownership overlap rules (D-065): is a candidate independent of the target? Synthetic data only."""

import pytest

from comps.peers.ownership import (
    MAX_NAME_SHARED,
    Party,
    find_holdings,
    holding_of,
    name_tokens,
    ownership_link,
    parent_from_description,
    same_business,
)


def rare(_phrase: str) -> int:
    """Name-frequency function: every name is rare (one company carries it)."""
    return 1


def common(_phrase: str) -> int:
    """Name-frequency function: the name is a generic word used by many companies."""
    return MAX_NAME_SHARED + 1


# --------------------------------------------------------------------------------------------
# Signal 1 input: the parent named in the provider's description
# --------------------------------------------------------------------------------------------

def test_parent_read_from_subsidiary_sentence():
    text = ("Maruti Suzuki India Limited manufactures and sells cars in India. "
            "The company was founded in 1981 and is based in New Delhi, India. "
            "Maruti Suzuki India Limited operates as a subsidiary of Suzuki Motor Corporation.")
    assert parent_from_description(text) == "Suzuki Motor Corporation"


def test_parent_read_from_is_a_subsidiary_wording():
    assert parent_from_description("Acme Ltd is a subsidiary of Parent Holdings plc.") == "Parent Holdings plc"


def test_parent_read_allows_a_few_words_before_subsidiary():
    text = "Acme Ltd is a wholly-owned listed subsidiary of Parent Holdings plc."
    assert parent_from_description(text) == "Parent Holdings plc"


def test_parent_stops_at_the_end_of_the_sentence():
    text = "Acme operates as a subsidiary of Parent Corp. It sells widgets across Europe."
    assert parent_from_description(text) == "Parent Corp"


@pytest.mark.parametrize("text", [None, "", "   ", "Acme sells widgets and has no parent.",
                                  "Acme has a subsidiary in Brazil."])
def test_no_parent_when_description_does_not_say_so(text):
    assert parent_from_description(text) is None


# --------------------------------------------------------------------------------------------
# Name tokens
# --------------------------------------------------------------------------------------------

def test_name_tokens_drop_legal_forms_and_case():
    assert name_tokens("Hindustan Unilever Limited") == ("hindustan", "unilever")
    assert name_tokens("Unilever PLC") == ("unilever",)


def test_name_tokens_of_missing_name_is_empty():
    assert name_tokens(None) == ()
    assert name_tokens("") == ()


# --------------------------------------------------------------------------------------------
# Signal 3 building blocks: same business and which one is the holding
# --------------------------------------------------------------------------------------------

def _pair(**b):
    a = Party("HOLD", "Holding SE", revenue=80e9, ebitda=20e9, currency="EUR", market_cap=100e9)
    base = dict(ticker="OPCO", name="Opco SA", revenue=80e9, ebitda=20e9, currency="EUR", market_cap=300e9)
    base.update(b)
    return a, Party(**base)


def test_identical_revenue_is_the_same_business():
    a, b = _pair()
    assert same_business(a, b)


def test_revenue_is_compared_to_one_part_in_100000():
    a, b = _pair(revenue=80e9 * (1 + 5e-6))      # 0.0005% apart: inside the tolerance
    assert same_business(a, b)
    a, b = _pair(revenue=80e9 * (1 + 5e-5))      # 0.005% apart: outside
    assert not same_business(a, b)


def test_different_currencies_with_equal_numbers_are_not_the_same_business():
    # 80bn euro and 80bn dollars are different amounts, so equal digits prove nothing.
    a, b = _pair(currency="USD")
    assert not same_business(a, b)


def test_missing_currency_is_not_the_same_business():
    a, b = _pair(currency=None)
    assert not same_business(a, b)


@pytest.mark.parametrize("revenue", [None, 0.0, -5.0, float("nan")])
def test_unusable_revenue_is_not_the_same_business(revenue):
    a, b = _pair(revenue=revenue)
    assert not same_business(a, b)


def test_ebitda_more_than_5_percent_apart_is_not_the_same_business():
    a, b = _pair(ebitda=20e9 * 1.06)
    assert not same_business(a, b)


def test_ebitda_within_5_percent_is_still_the_same_business():
    a, b = _pair(ebitda=20e9 * 1.04)
    assert same_business(a, b)


def test_missing_or_negative_ebitda_is_ignored_when_revenue_matches():
    a, b = _pair(ebitda=None)
    assert same_business(a, b)
    a, b = _pair(ebitda=-1e9)
    assert same_business(a, b)


def test_holding_is_the_one_with_the_smaller_market_value():
    a, b = _pair()                                   # holding is a: a third of the operating company
    assert holding_of(a, b) is a
    assert holding_of(b, a) is a


def test_two_lines_of_one_company_are_too_close_to_call():
    # Market values within 90% of each other: two listings of one company, not a holding and its asset.
    a, b = _pair(market_cap=100e9 / 0.95)
    assert holding_of(a, b) is None


def test_exactly_at_the_size_limit_still_counts_as_holding():
    a, b = _pair(market_cap=100e9 / 0.90)
    assert holding_of(a, b) is a


@pytest.mark.parametrize("cap", [None, 0.0, -1.0, float("nan")])
def test_holding_unknown_without_a_usable_market_value(cap):
    a, b = _pair(market_cap=cap)
    assert holding_of(a, b) is None


# --------------------------------------------------------------------------------------------
# ownership_link, signal 1: named parent
# --------------------------------------------------------------------------------------------

def test_candidate_names_the_target_as_its_parent():
    target = Party("SUZ", "Suzuki Motor Corporation", country="Japan")
    cand = Party("MARUTI", "Maruti Suzuki India Limited", country="India",
                 parent_name="Suzuki Motor Corporation")
    why = ownership_link(cand, target)
    assert why is not None and why.startswith("listed subsidiary of the target")


def test_target_names_the_candidate_as_its_parent():
    target = Party("MARUTI", "Maruti Suzuki India Limited", country="India",
                   parent_name="Suzuki Motor Corporation")
    cand = Party("SUZ", "Suzuki Motor Corporation", country="Japan")
    why = ownership_link(cand, target)
    assert why is not None and why.startswith("parent of the target")


def test_named_parent_works_inside_one_country_too():
    target = Party("P", "Parent Corp", country="Italy")
    cand = Party("S", "Sub Spa", country="Italy", parent_name="Parent Corporation")
    assert ownership_link(cand, target) is not None


def test_named_parent_of_a_different_company_is_no_link():
    target = Party("T", "Target Corp", country="Italy")
    cand = Party("S", "Sub Spa", country="Italy", parent_name="Somebody Else Group")
    assert ownership_link(cand, target) is None


# --------------------------------------------------------------------------------------------
# ownership_link, signal 3: same consolidated business
# --------------------------------------------------------------------------------------------

def test_candidate_is_the_holding_of_the_target():
    target = Party("OPCO", "Operating Co", revenue=80e9, ebitda=20e9, currency="EUR", market_cap=300e9)
    cand = Party("HOLD", "Holding Co", revenue=80e9, ebitda=20e9, currency="EUR", market_cap=100e9)
    assert ownership_link(cand, target).startswith("holding company of the target")


def test_target_is_the_holding_of_the_candidate():
    target = Party("HOLD", "Holding Co", revenue=80e9, currency="EUR", market_cap=100e9)
    cand = Party("OPCO", "Operating Co", revenue=80e9, currency="EUR", market_cap=300e9)
    assert ownership_link(cand, target).startswith("operating company that the target is the holding company of")


def test_same_revenue_but_too_close_to_call_still_links():
    target = Party("A", "Alpha Co", revenue=5e9, currency="USD", market_cap=10e9)
    cand = Party("B", "Beta Co", revenue=5e9, currency="USD", market_cap=10.2e9)
    assert ownership_link(cand, target) == "reports the same revenue as the target: one consolidates the other"


def test_same_revenue_without_market_values_still_links():
    target = Party("A", "Alpha Co", revenue=5e9, currency="USD")
    cand = Party("B", "Beta Co", revenue=5e9, currency="USD")
    assert "same revenue" in ownership_link(cand, target)


def test_different_currencies_equal_numbers_no_link():
    target = Party("A", "Alpha Co", revenue=5e9, currency="USD", market_cap=10e9)
    cand = Party("B", "Beta Co", revenue=5e9, currency="EUR", market_cap=3e9)
    assert ownership_link(cand, target) is None


def test_ebitda_differing_by_more_than_5_percent_no_link():
    target = Party("A", "Alpha Co", revenue=5e9, ebitda=1.0e9, currency="USD", market_cap=10e9)
    cand = Party("B", "Beta Co", revenue=5e9, ebitda=1.2e9, currency="USD", market_cap=3e9)
    assert ownership_link(cand, target) is None


# --------------------------------------------------------------------------------------------
# ownership_link, signal 2: shared name + closely held + different country
# --------------------------------------------------------------------------------------------

def _hul():
    return Party("HUL", "Hindustan Unilever Limited", country="India", insiders_held=0.62)


def _unilever():
    return Party("ULVR", "Unilever PLC", country="United Kingdom", insiders_held=0.02)


def test_locally_listed_subsidiary_is_linked_when_candidate():
    # Target Unilever, candidate Hindustan Unilever: the candidate carries the target's name and is
    # 62% held by insiders (mostly Unilever itself), in another country.
    why = ownership_link(_hul(), _unilever(), name_frequency=rare)
    assert why is not None and "62%" in why and "listed subsidiary or affiliate" in why


def test_locally_listed_subsidiary_is_linked_when_target():
    # Same pair, the other way round: the target is Hindustan Unilever, the candidate is the parent.
    why = ownership_link(_unilever(), _hul(), name_frequency=rare)
    assert why is not None and "62%" in why and "parent or an affiliate" in why


def test_same_country_shared_name_is_no_link():
    # "Bank of India" sits inside "State Bank of India" but both are Indian: left to signal 1.
    sbi = Party("SBIN", "State Bank of India", country="India", insiders_held=0.57)
    boi = Party("BANKINDIA", "Bank of India", country="India", insiders_held=0.80)
    assert ownership_link(sbi, boi, name_frequency=rare) is None
    assert ownership_link(boi, sbi, name_frequency=rare) is None


def test_unknown_country_is_no_link():
    cand = Party("HUL", "Hindustan Unilever Limited", country=None, insiders_held=0.62)
    assert ownership_link(cand, _unilever(), name_frequency=rare) is None


def test_generic_name_frequency_above_limit_is_no_link():
    assert ownership_link(_hul(), _unilever(), name_frequency=common) is None


def test_name_frequency_exactly_at_limit_still_links():
    assert ownership_link(_hul(), _unilever(), name_frequency=lambda p: MAX_NAME_SHARED) is not None


def test_single_word_shared_name_without_frequency_function_is_no_link():
    # Without a universe to count in, "unilever" alone is not enough to link two companies.
    assert ownership_link(_hul(), _unilever()) is None


def test_two_word_shared_name_without_frequency_function_links():
    target = Party("T", "Tata Motors", country="India")
    cand = Party("TJ", "Tata Motors Jaguar Land Rover", country="United Kingdom", insiders_held=0.7)
    assert ownership_link(cand, target) is not None


@pytest.mark.parametrize("held", [None, 0.0, 0.19, 0.1999])
def test_insiders_below_20_percent_or_missing_is_no_link(held):
    cand = Party("HUL", "Hindustan Unilever Limited", country="India", insiders_held=held)
    assert ownership_link(cand, _unilever(), name_frequency=rare) is None


def test_insiders_exactly_20_percent_links():
    cand = Party("HUL", "Hindustan Unilever Limited", country="India", insiders_held=0.20)
    assert ownership_link(cand, _unilever(), name_frequency=rare) is not None


def test_only_the_longer_named_company_needs_the_insider_stake():
    # The parent (short name) has no insider stake of its own; the rule looks at the longer name.
    target = Party("ULVR", "Unilever PLC", country="United Kingdom", insiders_held=0.90)
    cand = Party("HUL", "Hindustan Unilever Limited", country="India", insiders_held=0.05)
    assert ownership_link(cand, target, name_frequency=rare) is None


def test_short_names_under_five_letters_never_link():
    target = Party("T", "ABB", country="Switzerland")
    cand = Party("TI", "ABB India", country="India", insiders_held=0.75)
    # "abb" has 3 letters: too short to be a distinctive shared name, whatever the frequency says.
    assert ownership_link(cand, target, name_frequency=rare) is None


def test_unrelated_companies_have_no_link():
    a = Party("A", "Alpha Industries", country="Germany", insiders_held=0.5, revenue=1e9, currency="EUR",
              market_cap=5e9)
    b = Party("B", "Beta Holdings", country="France", insiders_held=0.5, revenue=2e9, currency="EUR",
              market_cap=6e9)
    assert ownership_link(a, b, name_frequency=rare) is None


# --------------------------------------------------------------------------------------------
# find_holdings
# --------------------------------------------------------------------------------------------

def test_find_holdings_maps_holding_to_operating_company():
    parties = [
        Party("OPCO", "Operating Co", revenue=80e9, ebitda=20e9, currency="EUR", market_cap=300e9),
        Party("HOLD", "Holding Co", revenue=80e9, ebitda=20e9, currency="EUR", market_cap=100e9),
        Party("OTHER", "Other Co", revenue=10e9, ebitda=2e9, currency="EUR", market_cap=40e9),
    ]
    assert find_holdings(parties) == {"HOLD": "OPCO"}


def test_find_holdings_skips_pairs_with_incomparable_market_values():
    parties = [
        Party("A", "Alpha", revenue=5e9, currency="USD", market_cap=10e9),
        Party("B", "Beta", revenue=5e9, currency="USD", market_cap=10.5e9),     # too close to call
        Party("C", "Gamma", revenue=7e9, currency="USD", market_cap=None),
        Party("D", "Delta", revenue=7e9, currency="USD", market_cap=3e9),       # no value for C
    ]
    assert find_holdings(parties) == {}


def test_find_holdings_ignores_different_currencies():
    parties = [
        Party("A", "Alpha", revenue=5e9, currency="USD", market_cap=10e9),
        Party("B", "Beta", revenue=5e9, currency="EUR", market_cap=1e9),
    ]
    assert find_holdings(parties) == {}


def test_find_holdings_ignores_the_same_ticker_twice():
    p = Party("A", "Alpha", revenue=5e9, currency="USD", market_cap=10e9)
    assert find_holdings([p, p]) == {}


def test_find_holdings_empty():
    assert find_holdings([]) == {}


# ------------------------------------------------------------------ holding parent without consolidation

def test_holding_parent_without_revenue_is_a_holding_company():
    from comps.peers.ownership import holding_parent_of
    holding = Party("HOLD", "Alpha Holding SE", "Germany", revenue=None, currency="EUR")
    operating = Party("OPER", "Beta Motors AG", "Germany", parent_name="Alpha Holding SE",
                      revenue=300e9, currency="EUR")
    assert holding_parent_of(holding, operating)
    assert not holding_parent_of(operating, holding)          # the subsidiary is never the holding


def test_holding_parent_with_a_sliver_of_revenue_still_counts():
    from comps.peers.ownership import HOLDING_PARENT_MAX_REVENUE, holding_parent_of
    operating = Party("OPER", "Beta Motors AG", "Germany", parent_name="Alpha Holding SE",
                      revenue=100.0, currency="EUR")
    below = Party("HOLD", "Alpha Holding SE", "Germany", revenue=100.0 * HOLDING_PARENT_MAX_REVENUE - 0.01, currency="EUR")
    at = Party("HOLD", "Alpha Holding SE", "Germany", revenue=100.0 * HOLDING_PARENT_MAX_REVENUE, currency="EUR")
    assert holding_parent_of(below, operating)
    assert not holding_parent_of(at, operating)               # the limit itself is not "less than a tenth"


def test_operating_parent_that_consolidates_is_not_a_holding_company():
    from comps.peers.ownership import holding_parent_of
    parent = Party("PAR", "Gamma Energy Corporation", "United States", revenue=390e9, currency="USD")
    sub = Party("SUB", "Delta Oil Limited", "Canada", parent_name="Gamma Energy Corporation",
                revenue=56e9, currency="CAD")
    assert not holding_parent_of(parent, sub)                 # different currencies: sizes not comparable, no guess
    same_ccy = Party("SUB", "Delta Oil Limited", "Canada", parent_name="Gamma Energy Corporation",
                     revenue=56e9, currency="USD")
    assert not holding_parent_of(parent, same_ccy)            # the parent's revenue is larger: it consolidates


def test_holding_parent_needs_the_provider_to_name_it():
    from comps.peers.ownership import holding_parent_of
    holding = Party("HOLD", "Alpha Holding SE", "Germany", revenue=None, currency="EUR")
    unrelated = Party("OPER", "Beta Motors AG", "Germany", parent_name="Someone Else GmbH", revenue=300e9, currency="EUR")
    no_parent = Party("OPER", "Beta Motors AG", "Germany", revenue=300e9, currency="EUR")
    assert not holding_parent_of(holding, unrelated)
    assert not holding_parent_of(holding, no_parent)
