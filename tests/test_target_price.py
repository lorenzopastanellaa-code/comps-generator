"""Peer-implied target price (D-067): blend of the implied share prices, weights, left-out reasons.

Base target (tests.conftest.make_company): 100 shares at 10.00, market cap 1,000, net debt items that
add 250 to equity value to reach EV (debt 300 + preferred 10 + minorities 40 - cash 100), LTM EBITDA 250,
net income 80 here. Every peer has the same market cap (1,000) but its own revenue and profit, so each
multiple has four different peer values.
"""

from dataclasses import replace
from datetime import date

import pytest

from comps.calc.multiples import MULTIPLE_SPECS, SPECS_BY_KEY, build_comps
from comps.calc.target_price import (
    EQUITY_KEYS,
    MIN_PEERS,
    WeightsError,
    clean_weights,
    current_price,
    parse_weights,
    target_price,
    trading_currency,
)
from comps.data.fx import FxQuote, convert_company
from tests.conftest import make_company

ALL_KEYS = [s.key for s in MULTIPLE_SPECS]
EV_KEYS = [s.key for s in MULTIPLE_SPECS if s.numerator == "ev"]
SCALES = [0.8, 0.95, 1.25, 1.6]                  # size of each peer's operations
PEER_NET_INCOME = [100.0, 80.0, 50.0, 125.0]     # -> P/E 10.0, 12.5, 20.0, 8.0 at a market cap of 1,000


def make_peers(n=4, **overrides):
    out = []
    for i in range(n):
        rev = 1250.0 * SCALES[i]
        fields = dict(revenue_ltm=rev, revenue_ntm=1.10 * rev, ebitda_ltm=0.20 * rev, ebitda_ntm=0.22 * rev,
                      ebit_ltm=0.10 * rev, ebit_ntm=0.11 * rev,
                      net_income_ltm=PEER_NET_INCOME[i], net_income_ntm=PEER_NET_INCOME[i] * 1.2)
        fields.update(overrides)
        out.append(make_company(f"P{i}", **fields))
    return out


def make_target(**overrides):
    fields = dict(revenue_ltm=1250.0, revenue_ntm=1375.0, ebitda_ltm=250.0, ebitda_ntm=275.0, ebit_ltm=125.0,
                  ebit_ntm=137.5, net_income_ltm=80.0, net_income_ntm=100.0)
    fields.update(overrides)
    return make_company("TGT", **fields)


def result_for(target=None, peers=None):
    return build_comps(peers if peers is not None else make_peers(), target if target is not None else make_target())


def implied_prices(res, key):
    iv = res.implied[key]
    return [p.share_price_local for p in (iv.low, iv.mid, iv.high)]


def left_out(tp):
    return {x.key: x.reason for x in tp.left_out}


# =============================================================================================
# Default: equal weights over every usable multiple
# =============================================================================================

def test_default_weights_are_equal_over_usable_multiples():
    tp = target_price(result_for())
    assert tp.valid and not tp.custom_weights and not tp.financial
    assert [line.key for line in tp.used] == ALL_KEYS            # all eight multiples give a price here
    assert all(line.weight == pytest.approx(1 / 8) for line in tp.used)
    assert sum(tp.weights.values()) == pytest.approx(1.0)
    assert tp.left_out == ()
    assert tp.weights_text().startswith("equal weights: EV / LTM Revenue 12%")


def test_blend_equals_the_hand_calculation_from_the_implied_prices():
    res = result_for()
    tp = target_price(res)
    for point, got in zip(range(3), (tp.low, tp.mid, tp.high)):
        by_hand = sum(implied_prices(res, k)[point] for k in ALL_KEYS) / 8
        assert got == pytest.approx(by_hand, rel=1e-12)
    assert tp.low < tp.mid < tp.high


def test_p_e_price_matches_an_independent_hand_calculation():
    # Peer P/E (market cap 1,000 / net income 100, 80, 50, 125) = 10, 12.5, 20, 8: sorted 8, 10, 12.5, 20.
    # 25th percentile 9.5x, median 11.25x, 75th percentile 14.375x. Target net income 80, 100 shares:
    # price = P/E x 80 / 100.
    tp = target_price(result_for(), {"pe_ltm": 1})
    assert (tp.low, tp.mid, tp.high) == pytest.approx((9.5 * 0.8, 11.25 * 0.8, 14.375 * 0.8))


@pytest.mark.parametrize("key", ALL_KEYS)
def test_a_single_100_percent_weight_equals_that_multiples_implied_price_exactly(key):
    res = result_for()
    tp = target_price(res, {key: 100})
    low, mid, high = implied_prices(res, key)
    assert (tp.low, tp.mid, tp.high) == (low, mid, high)         # exactly, not approximately
    assert tp.weights == {key: 1.0}


def test_blend_never_leaves_the_range_of_the_implied_prices():
    res = result_for()
    tp = target_price(res)
    for point, got in enumerate((tp.low, tp.mid, tp.high)):
        prices = [implied_prices(res, k)[point] for k in ALL_KEYS]
        assert min(prices) <= got <= max(prices)


# =============================================================================================
# Upside and currency
# =============================================================================================

def test_upside_is_mid_over_current_price_minus_one():
    tp = target_price(result_for())
    assert tp.current == 10.0 and tp.currency == "USD"
    assert tp.upside == pytest.approx(tp.mid / 10.0 - 1)


def test_upside_none_without_a_price_or_a_result():
    tp = target_price(result_for())
    assert replace(tp, current=None).upside is None
    assert replace(tp, current=0.0).upside is None
    assert replace(tp, mid=None).upside is None


class StubFx:
    name = "stub"
    RATES = {"EUR": 1.10, "GBP": 1.25}

    def rate(self, base, quote, as_of):
        return FxQuote(base, quote, 1.0 if base == quote else self.RATES[base], as_of, "stub")


def to_usd(c):
    return convert_company(c, "USD", date(2026, 12, 11), StubFx())


def test_upside_is_in_the_trading_currency_when_everything_is_converted():
    # A euro company quoted at EUR 10.00; the comps are in USD (rate 1.10) so the quote is USD 11.00 there.
    eur = make_target(price_currency="EUR", financial_currency="EUR", estimates_currency="EUR")
    res = result_for(to_usd(eur), [to_usd(p) for p in make_peers()])    # peers: USD -> USD, rate 1.0
    tp = target_price(res)
    assert res.target.company.price == pytest.approx(11.0)
    assert tp.currency == "EUR" and trading_currency(res) == "EUR"
    assert tp.current == pytest.approx(10.0) and current_price(res) == pytest.approx(10.0)
    # the blend is the average of the implied prices already expressed in euro
    by_hand = sum(implied_prices(res, k)[1] for k in ALL_KEYS) / 8
    assert tp.mid == pytest.approx(by_hand)
    assert tp.upside == pytest.approx(tp.mid / 10.0 - 1)
    # and it is not the USD price divided by one for the wrong currency
    assert tp.mid != pytest.approx(res.implied["pe_ltm"].mid.share_price)


def test_price_currency_different_from_reporting_currency():
    # Quoted in pounds, accounts in euro: the upside compares pounds with pounds.
    c = make_target(price_currency="GBP", financial_currency="EUR", estimates_currency="EUR")
    res = result_for(to_usd(c), make_peers())
    tp = target_price(res)
    assert tp.currency == "GBP"
    assert tp.current == pytest.approx(10.0)                      # 12.5 USD / 1.25
    assert res.target.company.price == pytest.approx(12.5)
    assert tp.mid == pytest.approx(sum(implied_prices(res, k)[1] for k in ALL_KEYS) / 8)
    assert tp.upside == pytest.approx(tp.mid / tp.current - 1)


# =============================================================================================
# Custom weights
# =============================================================================================

def test_custom_weights_are_rescaled_over_the_multiples_used():
    res = result_for()
    tp = target_price(res, {"ev_ebitda_ltm": 1, "pe_ltm": 3})
    assert tp.custom_weights
    assert tp.weights == pytest.approx({"ev_ebitda_ltm": 0.25, "pe_ltm": 0.75})
    for point, got in enumerate((tp.low, tp.mid, tp.high)):
        by_hand = 0.25 * implied_prices(res, "ev_ebitda_ltm")[point] + 0.75 * implied_prices(res, "pe_ltm")[point]
        assert got == pytest.approx(by_hand)
    assert tp.weights_text() == "custom weights: EV / LTM EBITDA 25%, P / E LTM 75%"


def test_weights_need_not_add_up_to_one_hundred():
    a = target_price(result_for(), {"ev_ebitda_ltm": 40, "pe_ltm": 60})
    b = target_price(result_for(), {"ev_ebitda_ltm": 0.4, "pe_ltm": 0.6})
    assert a.mid == pytest.approx(b.mid) and a.weights == pytest.approx(b.weights)


def test_a_weight_on_a_left_out_multiple_is_shared_among_the_others():
    # Only 2 peers have an NTM EBIT, so EV / NTM EBIT cannot be used; its weight of 2 goes to the rest.
    peers = [replace(p, ebit_ntm=None) if i >= 2 else p for i, p in enumerate(make_peers())]
    tp = target_price(result_for(peers=peers), {"ev_ebitda_ltm": 1, "pe_ltm": 1, "ev_ebit_ntm": 2})
    assert "ev_ebit_ntm" in left_out(tp)
    assert tp.weights == pytest.approx({"ev_ebitda_ltm": 0.5, "pe_ltm": 0.5})


def test_weight_of_zero_is_listed_as_left_out_with_the_reason():
    tp = target_price(result_for(), {"ev_ebitda_ltm": 1, "pe_ltm": 1, "pe_ntm": 0})
    assert left_out(tp)["pe_ntm"] == "weight set to 0%"
    assert "pe_ntm" not in tp.weights
    # every multiple the user did not name has weight zero too
    assert left_out(tp)["ev_revenue_ltm"] == "weight set to 0%"
    assert len(tp.left_out) == 6


def test_all_weights_zero_gives_no_valid_price():
    tp = target_price(result_for(), {"ev_ebitda_ltm": 0, "pe_ltm": 0})
    assert not tp.valid and tp.mid is None and tp.low is None and tp.high is None
    assert tp.used == () and tp.upside is None
    assert len(tp.left_out) == 8 and all(x.reason == "weight set to 0%" for x in tp.left_out)
    assert tp.weights_text() == "no multiple gives a valid price"
    assert tp.custom_weights


def test_empty_weights_dict_means_every_weight_is_zero_not_the_default():
    tp = target_price(result_for(), {})
    assert not tp.valid and tp.custom_weights


def test_weights_only_on_left_out_multiples_gives_no_valid_price():
    peers = [replace(p, ebit_ntm=None) if i >= 2 else p for i, p in enumerate(make_peers())]
    tp = target_price(result_for(peers=peers), {"ev_ebit_ntm": 1})
    assert not tp.valid
    assert "only 2 peers in the statistics" in left_out(tp)["ev_ebit_ntm"]


def test_invalid_weights_are_rejected_by_target_price_too():
    with pytest.raises(WeightsError):
        target_price(result_for(), {"not_a_multiple": 1})


# =============================================================================================
# Multiples that cannot be used
# =============================================================================================

def test_multiple_that_is_nm_for_the_target_is_left_out_with_the_nm_reason():
    tp = target_price(result_for(make_target(ebitda_ltm=-10.0)))
    assert left_out(tp)["ev_ebitda_ltm"] == "not meaningful (target LTM EBITDA negative or zero)"
    assert "ev_ebitda_ltm" not in tp.weights
    assert len(tp.used) == 7 and tp.weights["pe_ltm"] == pytest.approx(1 / 7)


def test_multiple_the_data_source_does_not_provide_is_left_out():
    tp = target_price(result_for(make_target(ebitda_ntm=None)))
    assert left_out(tp)["ev_ebitda_ntm"] == "not meaningful (target NTM EBITDA not available)"


def test_multiple_with_fewer_than_three_peers_is_left_out():
    peers = [replace(p, ebit_ntm=None) if i >= 2 else p for i, p in enumerate(make_peers())]
    tp = target_price(result_for(peers=peers))
    assert left_out(tp)["ev_ebit_ntm"] == "only 2 peers in the statistics (at least 3 needed)"
    peers = [replace(p, ebit_ntm=None) if i >= 1 else p for i, p in enumerate(make_peers())]
    assert left_out(target_price(result_for(peers=peers)))["ev_ebit_ntm"].startswith("only 1 peer in the statistics")


def test_exactly_three_peers_is_enough_and_the_minimum_can_be_raised():
    assert MIN_PEERS == 3
    res = result_for(peers=make_peers(3))
    assert target_price(res).valid and len(target_price(res).used) == 8
    strict = target_price(res, min_peers=4)
    assert not strict.valid and all("at least 4 needed" in x.reason for x in strict.left_out)


def test_multiple_with_no_valid_peer_multiple_is_left_out():
    tp = target_price(result_for(peers=make_peers(4, ebitda_ltm=-5.0)))
    assert left_out(tp)["ev_ebitda_ltm"] == "not meaningful (no valid peer multiples)"


def test_implied_price_at_or_below_zero_is_left_out_with_the_net_debt_reason():
    # Net debt of 1,000,000 swamps any peer-implied enterprise value: the implied equity is negative.
    tp = target_price(result_for(make_target(total_debt=1_000_000.0)))
    for key in EV_KEYS:
        assert left_out(tp)[key] == ("implied price at or below zero (net debt exceeds the peer-implied "
                                     "enterprise value)")
    assert set(tp.weights) == set(EQUITY_KEYS)                    # P/E does not depend on debt
    assert tp.mid > 0


def test_financial_target_uses_only_pe_multiples():
    bank = make_target(sector="Financial Services", industry="Banks - Diversified")
    tp = target_price(result_for(bank))
    assert tp.financial
    assert set(tp.weights) == {"pe_ltm", "pe_ntm"}
    assert tp.weights == pytest.approx({"pe_ltm": 0.5, "pe_ntm": 0.5})
    assert set(left_out(tp)) == set(EV_KEYS)
    assert all("only P/E is used" in r for r in left_out(tp).values())


def test_payment_company_in_a_financial_sector_keeps_ev_multiples():
    tp = target_price(result_for(make_target(sector="Financial Services", industry="Credit Services")))
    assert not tp.financial and len(tp.used) == 8


def test_holding_structure_target_leaves_out_ev_multiples():
    tp = target_price(result_for(make_target(minority_interest=500.0, minority_income_share=0.60)))
    assert not tp.financial
    assert set(tp.weights) == set(EQUITY_KEYS)
    for key in EV_KEYS:
        assert left_out(tp)[key].startswith("the target is a holding structure")


def test_left_out_is_listed_in_multiple_order():
    # An NM multiple, a zero-weight one and a net-debt one, all mixed: the list follows the table order.
    res = result_for(make_target(ebit_ntm=None))
    tp = target_price(res, {"ev_ebitda_ltm": 1, "ev_revenue_ltm": 0})
    keys_out = [x.key for x in tp.left_out]
    assert keys_out == sorted(keys_out, key=ALL_KEYS.index)
    assert "ev_ebit_ntm" in keys_out and keys_out[0] == "ev_revenue_ltm"


# =============================================================================================
# No target
# =============================================================================================

def test_result_without_a_target_is_not_valid_and_does_not_crash():
    res = build_comps(make_peers())
    tp = target_price(res)
    assert res.target is None
    assert not tp.valid and tp.mid is None and tp.upside is None and tp.current is None
    assert tp.used == () and tp.left_out == () and not tp.financial
    assert tp.currency == res.currency == "USD"
    assert current_price(res) is None and trading_currency(res) == "USD"
    assert not target_price(res, {"pe_ltm": 1}).valid


# =============================================================================================
# parse_weights, clean_weights, weights_text
# =============================================================================================

def test_parse_weights_basic_forms():
    assert parse_weights("ev_ebitda_ltm=1,pe_ntm=2") == {"ev_ebitda_ltm": 1.0, "pe_ntm": 2.0}
    assert parse_weights("ev_ebitda_ltm=40;pe_ntm=40;ev_revenue_ltm=20") == {
        "ev_ebitda_ltm": 40.0, "pe_ntm": 40.0, "ev_revenue_ltm": 20.0}
    assert parse_weights("  ev_ebitda_ltm = 1 ,  pe_ntm = 2.5  ") == {"ev_ebitda_ltm": 1.0, "pe_ntm": 2.5}
    assert parse_weights("EV_EBITDA_LTM=1, Pe_Ntm=2") == {"ev_ebitda_ltm": 1.0, "pe_ntm": 2.0}
    assert parse_weights("pe_ltm=1,;pe_ntm=1,") == {"pe_ltm": 1.0, "pe_ntm": 1.0}      # empty parts are skipped
    assert parse_weights("pe_ltm=1e1") == {"pe_ltm": 10.0}
    assert parse_weights("pe_ltm=0") == {"pe_ltm": 0.0}


@pytest.mark.parametrize("text", [None, "", "   ", "\n"])
def test_parse_weights_empty_means_default_weights(text):
    assert parse_weights(text) is None


def test_parse_weights_part_without_equals_sign_is_an_error():
    with pytest.raises(WeightsError, match="multiple=weight"):
        parse_weights("ev_ebitda_ltm=1,pe_ntm")


def test_parse_weights_unknown_multiple_is_an_error_and_lists_the_valid_ones():
    with pytest.raises(WeightsError, match="unknown multiple 'ev_ebitdaa_ltm'") as e:
        parse_weights("ev_ebitdaa_ltm=1")
    assert "pe_ntm" in str(e.value)


@pytest.mark.parametrize("value", ["-1", "abc", "", "inf", "-inf", "nan", "1,5"])
def test_parse_weights_bad_values_are_errors(value):
    with pytest.raises(WeightsError):
        parse_weights(f"pe_ltm={value}")


def test_parse_weights_later_value_for_the_same_multiple_wins():
    assert parse_weights("pe_ltm=1,pe_ltm=3") == {"pe_ltm": 3.0}


def test_clean_weights_validates_and_copies():
    src = {"pe_ltm": 2, "ev_ebitda_ltm": 0.5}
    out = clean_weights(src)
    assert out == {"pe_ltm": 2.0, "ev_ebitda_ltm": 0.5} and out is not src
    assert all(isinstance(v, float) for v in out.values())
    assert clean_weights(None) is None
    assert clean_weights({}) == {}


@pytest.mark.parametrize("bad", [{"nope": 1}, {"pe_ltm": -0.1}, {"pe_ltm": "x"}, {"pe_ltm": None},
                                 {"pe_ltm": float("inf")}, {"pe_ltm": float("nan")}])
def test_clean_weights_rejects_bad_input(bad):
    with pytest.raises(WeightsError):
        clean_weights(bad)


def test_weights_text_names_the_kind_of_weights():
    assert target_price(result_for(), {"pe_ltm": 1}).weights_text() == "custom weights: P / E LTM 100%"
    assert target_price(result_for(), {"pe_ltm": 0}).weights_text() == "no multiple gives a valid price"
    default = target_price(result_for(peers=make_peers(3)), None)
    assert default.weights_text().startswith("equal weights: ")


def test_every_multiple_key_is_a_valid_weight_key():
    assert clean_weights({k: 1 for k in SPECS_BY_KEY}) == {k: 1.0 for k in ALL_KEYS}


# =============================================================================================
# The weights control of the app: equal_weights, rebalance_weights, is_equal_weights
# =============================================================================================

from comps.calc.target_price import equal_weights, is_equal_weights, rebalance_weights  # noqa: E402


def test_equal_weights_split_100_percent_evenly():
    assert equal_weights(["a", "b", "c", "d"]) == {"a": 25.0, "b": 25.0, "c": 25.0, "d": 25.0}
    third = equal_weights(("x", "y", "z"))
    assert list(third) == ["x", "y", "z"] and all(v == pytest.approx(100 / 3) for v in third.values())
    assert sum(third.values()) == pytest.approx(100.0)
    assert equal_weights({"only": 7}) == {"only": 100.0}                  # any iterable of keys, a dict gives its keys
    assert equal_weights([]) == {}


def test_equal_weights_match_the_default_blend():
    res = result_for()
    usable = target_price(res).used
    weights = equal_weights(line.key for line in usable)
    assert target_price(res, weights).mid == pytest.approx(target_price(res).mid)


def test_rebalance_keeps_the_changed_weight_and_the_sum_at_100():
    out = rebalance_weights({"a": 25.0, "b": 25.0, "c": 25.0, "d": 25.0}, "a")
    assert out == {"a": 25.0, "b": 25.0, "c": 25.0, "d": 25.0}            # already balanced: nothing moves
    out = rebalance_weights({"a": 60.0, "b": 25.0, "c": 25.0, "d": 25.0}, "a")
    assert out["a"] == 60.0 and sum(out.values()) == pytest.approx(100.0)
    assert out["b"] == out["c"] == out["d"] == pytest.approx(40 / 3)


def test_rebalance_keeps_the_proportions_of_the_others():
    out = rebalance_weights({"a": 50.0, "b": 10.0, "c": 30.0, "d": 60.0}, "a")      # others were 10 : 30 : 60
    assert out["a"] == 50.0
    assert (out["b"], out["c"], out["d"]) == pytest.approx((5.0, 15.0, 30.0))
    assert sum(out.values()) == pytest.approx(100.0)


def test_rebalance_with_all_other_weights_zero_shares_the_rest_equally():
    out = rebalance_weights({"a": 40.0, "b": 0.0, "c": 0.0, "d": 0.0}, "a")
    assert out == {"a": 40.0, "b": 20.0, "c": 20.0, "d": 20.0}
    assert rebalance_weights({"a": 0.0, "b": 0.0}, "a") == {"a": 0.0, "b": 100.0}


def test_rebalance_a_single_multiple_is_always_100():
    assert rebalance_weights({"only": 30.0}, "only") == {"only": 100.0}
    assert rebalance_weights({"only": 0.0}, "only") == {"only": 100.0}


def test_rebalance_clips_the_changed_weight_to_0_and_100():
    high = rebalance_weights({"a": 250.0, "b": 50.0, "c": 50.0}, "a")
    assert high == {"a": 100.0, "b": 0.0, "c": 0.0}
    low = rebalance_weights({"a": -20.0, "b": 30.0, "c": 70.0}, "a")
    assert low["a"] == 0.0 and (low["b"], low["c"]) == pytest.approx((30.0, 70.0))
    assert sum(low.values()) == pytest.approx(100.0)


def test_rebalance_ignores_negative_values_in_the_others_and_keeps_the_order():
    out = rebalance_weights({"z": 10.0, "m": -5.0, "a": 30.0}, "z")
    assert list(out) == ["z", "m", "a"]                                    # same order as the input
    assert out["z"] == 10.0 and out["m"] == 0.0 and out["a"] == pytest.approx(90.0)


@pytest.mark.parametrize("changed", ["a", "b", "c"])
@pytest.mark.parametrize("value", [0.0, 12.5, 33.3, 80.0, 100.0])
def test_rebalance_sum_is_always_100(changed, value):
    start = {"a": 20.0, "b": 50.0, "c": 30.0}
    start[changed] = value
    out = rebalance_weights(start, changed)
    assert sum(out.values()) == pytest.approx(100.0) and out[changed] == value
    assert all(0.0 <= v <= 100.0 for v in out.values())


def test_rebalance_unknown_key_raises():
    with pytest.raises(WeightsError, match="unknown multiple 'zzz'"):
        rebalance_weights({"a": 50.0, "b": 50.0}, "zzz")


def test_rebalanced_weights_feed_target_price():
    res = result_for()
    keys = [line.key for line in target_price(res).used]
    start = equal_weights(keys)
    start[keys[0]] = 70.0
    weights = rebalance_weights(start, keys[0])
    tp = target_price(res, weights)
    assert tp.custom_weights and tp.weights[keys[0]] == pytest.approx(0.70)
    assert sum(tp.weights.values()) == pytest.approx(1.0)


def test_is_equal_weights():
    assert is_equal_weights({"a": 25.0, "b": 25.0, "c": 25.0, "d": 25.0})
    assert is_equal_weights({"a": 100 / 3, "b": 100 / 3, "c": 100 / 3})
    assert is_equal_weights({"a": 100.0})
    assert not is_equal_weights({"a": 50.0, "b": 30.0, "c": 20.0})
    assert not is_equal_weights({"a": 0.0, "b": 0.0})                      # all zero is not the default blend
    assert not is_equal_weights({})
    assert is_equal_weights({"a": 16.7, "b": 16.7000004}) and not is_equal_weights({"a": 16.7, "b": 16.71})
    assert is_equal_weights({"a": 16.7, "b": 16.75}, tolerance=0.1)
