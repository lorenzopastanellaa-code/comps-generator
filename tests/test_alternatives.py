"""Alternative peer sets (offline: a hand-built PeerSelection, no market data)."""

import math
import re

import pandas as pd
import pytest

from comps.data.models import ScreeningData
from comps.peers.alternatives import (
    MIN_PEERS,
    PeerSetOption,
    auto_option,
    build_alternatives,
    min_different,
    option_for,
)
from comps.peers.select import CANDIDATE_COLUMNS, PeerConfig, PeerSelection, TargetProfile

SECTOR, GROUP, IND = "Consumer Discretionary", "Automotive", "Automobiles"


def make_target(margin=0.30, growth=0.10) -> TargetProfile:
    scr = ScreeningData("TGT", "Target", "USD", 100e9, growth, margin, "test")
    return TargetProfile("TGT", "Target", "United States", SECTOR, GROUP, IND, "target|US", scr, 100e9, "TGT")


def cand(ticker, level, size_x, margin, growth, biz, score, manual=False, curated=False):
    """One candidate row. level: industry / group / sector / other. biz = business closeness 0-1."""
    ind, grp, sec = {
        "industry": (IND, GROUP, SECTOR),
        "group": ("Auto Parts", GROUP, SECTOR),
        "sector": ("Apparel", "Textiles", SECTOR),
        "other": ("Software", "Software & Services", "Information Technology"),
    }[level]
    row = dict.fromkeys(CANDIDATE_COLUMNS)
    row.update(ticker=ticker, name=ticker, country="United States", sector=sec, industry_group=grp, industry=ind,
               match="Manually added" if manual else level, route="description", market_cap_usd=100e9 * size_x,
               size_x=size_x, revenue_growth=growth, ebitda_margin=margin, description_similarity=biz,
               pts_business=42.0 * biz, pts_class=0.0, pts_margin=0.0, pts_growth=0.0, pts_size=0.0,
               score=score, manual=manual, curated=curated, flags="", rationale="")
    return row


def make_selection(rows, target=None) -> PeerSelection:
    df = pd.DataFrame(rows, columns=CANDIDATE_COLUMNS)
    df = df.sort_values("score", ascending=False, kind="stable").set_index("ticker")
    return PeerSelection(target or make_target(), df, [], PeerConfig(), pd.Timestamp("2026-12-14").date(),
                         band_usd=(10e9, 1000e9))


def universe_rows():
    """30 candidates. The automatic top 10 (by score) are the sector/other names with high business closeness;
    industry names are close in size but score lower, so the alternatives are clearly different."""
    rows = []
    # 8 same-industry names, sizes 0.5x ... 4x (distance from 1x differs), modest scores.
    for i, size in enumerate([0.9, 1.2, 0.7, 1.5, 0.5, 2.0, 3.0, 4.0]):
        rows.append(cand(f"IND{i}", "industry", size, margin=0.10 + 0.01 * i, growth=0.0, biz=0.3, score=40 - i))
    # 5 same-industry-group names.
    for i, size in enumerate([1.1, 0.8, 2.5, 0.3, 5.0]):
        rows.append(cand(f"GRP{i}", "group", size, margin=0.20, growth=0.05, biz=0.4, score=45 - i))
    # 10 sector / other names with the top blended scores and varied margins.
    for i in range(10):
        lvl = "sector" if i % 2 == 0 else "other"
        rows.append(cand(f"TOP{i}", lvl, 1.0 + 0.1 * i, margin=0.05 + 0.03 * i, growth=0.02 * i, biz=0.9 - 0.02 * i,
                         score=90 - i))
    # 7 more distant names (low business closeness, margins near the target's).
    for i in range(7):
        rows.append(cand(f"FAR{i}", "other", 1.0 + 0.2 * i, margin=0.30 + 0.002 * i, growth=0.10, biz=0.05, score=20 - i))
    return rows


@pytest.fixture
def sel():
    return make_selection(universe_rows())


# ---------------------------------------------------------------- automatic option

def test_auto_option_is_the_current_top_list(sel):
    a = auto_option(sel, 10)
    assert a.key == "auto"
    assert a.tickers == tuple(sel.top(10).index)
    assert list(a.frame.index) == list(a.tickers)
    assert "rule_value" in a.frame.columns
    assert a.frame["rule_value"].tolist() == a.frame["score"].tolist()


# ---------------------------------------------------------------- the three rules

def test_industry_rule_orders_by_size_then_fills_with_group(sel):
    opts = {o.key: o for o in build_alternatives(sel, 10, max_sets=3)}
    ind = opts["industry"]
    # 8 industry names first, nearest market cap first (|ln size_x| ascending) ...
    industry_names = [t for t in ind.tickers if t.startswith("IND")]
    assert ind.tickers[:8] == tuple(industry_names)
    dist = [abs(math.log(sel.candidates.at[t, "size_x"])) for t in industry_names]
    assert dist == sorted(dist)
    # ... then industry-group names fill the remaining places, nearest size first.
    assert ind.tickers[8:] == ("GRP0", "GRP1")
    # rule value = size closeness, falling with distance
    vals = ind.frame["rule_value"].tolist()
    assert vals[0] > vals[7] and all(0 <= v <= 1 for v in vals)
    # no sector / other names in this set
    assert not any(t.startswith(("TOP", "FAR")) for t in ind.tickers)


def test_profile_rule_orders_by_margin_and_growth_closeness(sel):
    prof = {o.key: o for o in build_alternatives(sel, 10, max_sets=3)}["profile"]
    fits = prof.frame["rule_value"].tolist()
    assert fits == sorted(fits, reverse=True)
    # closeness of the winners: margins within a few points of the target's 30% (FAR names are excluded by
    # the business floor, so the winners are descriptions-close names with the closest profile)
    assert all(t not in prof.tickers for t in [f"FAR{i}" for i in range(7)])
    assert prof.tickers[0].startswith(("TOP", "GRP", "IND"))
    # among the sector/other names, margins 0.05+0.03i: the closest to the target's 0.30 (i=8: 0.29) comes
    # before the furthest (i=0: 0.05)
    assert prof.tickers.index("TOP8") < prof.tickers.index("TOP0") if "TOP0" in prof.tickers else True
    assert "TOP8" in prof.tickers


def test_profile_rule_drops_names_below_the_business_floor(sel):
    prof = {o.key: o for o in build_alternatives(sel, 10, max_sets=3)}["profile"]
    biz = prof.frame["pts_business"] / 42.0
    assert (biz > 0.25).all()


def test_profile_rule_breaks_ties_on_business_closeness():
    rows = [cand("A", "other", 1.0, 0.30, 0.10, biz=0.5, score=50),
            cand("B", "other", 1.0, 0.30, 0.10, biz=0.9, score=40),
            cand("C", "other", 1.0, 0.30, 0.10, biz=0.7, score=45)]
    rows += [cand(f"X{i}", "other", 1.0, 0.30, 0.10, biz=0.3 + 0.01 * i, score=10 - i) for i in range(5)]
    from comps.peers.alternatives import _rank_profile
    ranked, _ = _rank_profile(make_selection(rows))
    assert list(ranked.index[:3]) == ["B", "C", "A"]


def test_business_rule_is_different_when_description_and_score_disagree():
    # Score favours margin-twins with weak descriptions; the business rule must pick the best descriptions.
    rows = [cand(f"M{i}", "industry", 1.0, 0.30, 0.10, biz=0.1, score=90 - i) for i in range(10)]
    rows += [cand(f"D{i}", "other", 1.0, 0.00, 0.50, biz=0.95 - 0.01 * i, score=30 - i) for i in range(10)]
    s = make_selection(rows)
    biz = option_for(s, "business", 10)
    assert biz.tickers == tuple(f"D{i}" for i in range(10))
    assert biz.frame["rule_value"].tolist() == sorted(biz.frame["rule_value"].tolist(), reverse=True)
    assert "business" not in {o.key for o in build_alternatives(s, 10)}      # not shipped by default
    assert "business" not in {o.key for o in build_alternatives(s, 10, max_sets=2)}


# ---------------------------------------------------------------- default set and ordering

def test_default_returns_industry_then_profile_never_auto(sel):
    alts = build_alternatives(sel, 10)
    assert [o.key for o in alts] == ["industry", "profile"]
    assert all(o.key != "auto" for o in alts)


def test_max_sets_limits_and_zero_gives_nothing(sel):
    assert [o.key for o in build_alternatives(sel, 10, max_sets=1)] == ["industry"]
    assert build_alternatives(sel, 10, max_sets=0) == []


def test_option_fields(sel):
    for o in [auto_option(sel, 10), *build_alternatives(sel, 10, max_sets=3)]:
        assert isinstance(o, PeerSetOption)
        assert re.fullmatch(r"[a-z0-9_-]+", o.key)
        assert 0 < len(o.label) <= 30
        assert o.how.endswith(".") and o.value_label
        assert list(o.frame.index) == list(o.tickers)
        assert list(o.frame.columns) == [*sel.candidates.columns, "rule_value"]
        with pytest.raises(Exception):
            o.key = "x"                  # frozen


# ---------------------------------------------------------------- gates

def test_min_different_scales_with_n():
    assert min_different(10) == 3 and min_different(5) == 3 and min_different(15) == 5


def test_set_with_fewer_than_five_peers_is_not_offered():
    # only 4 industry-group-or-better names exist: the industry rule cannot make 5 peers
    rows = [cand(f"I{i}", "industry", 1.0 + 0.1 * i, 0.10, 0.0, 0.3, score=10 - i) for i in range(4)]
    rows += [cand(f"T{i}", "sector", 1.0, 0.1, 0.0, 0.8, score=90 - i) for i in range(10)]
    keys = [o.key for o in build_alternatives(make_selection(rows), 10)]
    assert "industry" not in keys
    assert MIN_PEERS == 5


def test_set_with_exactly_five_peers_is_offered():
    rows = [cand(f"I{i}", "industry", 1.0 + 0.1 * i, 0.10, 0.0, 0.3, score=10 - i) for i in range(5)]
    rows += [cand(f"T{i}", "sector", 1.0, 0.1, 0.0, 0.8, score=90 - i) for i in range(10)]
    ind = [o for o in build_alternatives(make_selection(rows), 10) if o.key == "industry"]
    assert len(ind) == 1 and len(ind[0].tickers) == 5


def test_set_too_close_to_the_automatic_list_is_not_offered():
    # All 10 candidates are same-industry, so the industry rule re-picks the automatic names.
    rows = [cand(f"I{i}", "industry", 1.0 + 0.1 * i, 0.30, 0.10, 0.9, score=90 - i) for i in range(10)]
    assert build_alternatives(make_selection(rows), 10) == []


def test_exactly_three_new_names_is_enough_two_is_not():
    def build(new):
        # automatic top 10 = A0..A9. The 'industry' names: 10-new of them are also in the top 10.
        rows = [cand(f"A{i}", "industry" if i < 10 - new else "sector", 1.0 + 0.05 * i, 0.30, 0.1, 0.9, score=90 - i)
                for i in range(10)]
        rows += [cand(f"N{i}", "industry", 1.0 + 0.5 * (i + 1), 0.30, 0.1, 0.9, score=50 - i) for i in range(new)]
        return [o.key for o in build_alternatives(make_selection(rows), 10, max_sets=1)]
    assert build(3) == ["industry"]
    assert build(2) == []


def test_identical_alternative_sets_are_not_listed_twice():
    # Same ten names win both rules: the second identical set adds nothing.
    rows = [cand(f"C{i}", "industry", 1.0, 0.30, 0.10, 0.9, score=30 - i) for i in range(10)]
    rows += [cand(f"T{i}", "other", 1.0, 0.90, 0.9, 0.9, score=90 - i) for i in range(10)]
    keys = [o.key for o in build_alternatives(make_selection(rows), 10)]
    assert keys == ["industry"]


def test_empty_when_nothing_qualifies():
    empty = make_selection([])
    assert build_alternatives(empty, 10) == []
    # target with no EBITDA margin: profile rule unavailable
    s = make_selection(universe_rows(), make_target(margin=None))
    assert "profile" not in [o.key for o in build_alternatives(s, 10)]


# ---------------------------------------------------------------- manual inclusions, exclusions

def test_manual_inclusions_stay_in_every_set():
    rows = universe_rows() + [cand("MAN", "other", 0.2, 0.90, 0.9, biz=0.0, score=1, manual=True)]
    s = make_selection(rows)
    assert "MAN" in auto_option(s, 10).tickers
    alts = build_alternatives(s, 10, max_sets=3)
    assert alts
    for o in alts:
        assert o.tickers[0] == "MAN"            # manual first, as in the automatic list
        assert len(o.tickers) == 10             # and it takes one of the n places
        assert "MAN" in o.frame.index
        assert math.isfinite(o.frame.at["MAN", "rule_value"]) or o.key == "profile"


def test_excluded_tickers_are_not_candidates_so_never_appear(sel):
    gone = sel.candidates.drop(index=["IND0", "TOP0"])
    s2 = PeerSelection(sel.target, gone, [], sel.config, sel.as_of, band_usd=sel.band_usd)
    for o in build_alternatives(s2, 10, max_sets=3):
        assert "IND0" not in o.tickers and "TOP0" not in o.tickers


# ---------------------------------------------------------------- determinism and option_for

def test_deterministic(sel):
    a = [(o.key, o.tickers, o.frame["rule_value"].tolist()) for o in build_alternatives(sel, 10, max_sets=3)]
    shuffled = make_selection(universe_rows()[::-1])
    b = [(o.key, o.tickers, o.frame["rule_value"].tolist()) for o in build_alternatives(shuffled, 10, max_sets=3)]
    assert a == b                               # insertion order of candidates does not matter
    assert a == [(o.key, o.tickers, o.frame["rule_value"].tolist()) for o in build_alternatives(sel, 10, max_sets=3)]


def test_does_not_mutate_the_selection(sel):
    before = sel.candidates.copy()
    build_alternatives(sel, 10, max_sets=3)
    auto_option(sel, 10)
    pd.testing.assert_frame_equal(sel.candidates, before)


def test_option_for(sel):
    assert option_for(sel, "auto", 10).tickers == auto_option(sel, 10).tickers
    assert option_for(sel, "industry", 10).tickers == build_alternatives(sel, 10)[0].tickers
    with pytest.raises(ValueError):          # usable rules only: 'business' is not different enough here
        option_for(sel, "business", 10)


def test_option_for_unknown_key_lists_valid_keys(sel):
    with pytest.raises(ValueError) as e:
        option_for(sel, "nonsense", 10)
    msg = str(e.value)
    assert "nonsense" in msg and "auto" in msg and "industry" in msg and "profile" in msg


def test_option_for_key_not_available_for_this_company():
    rows = [cand(f"I{i}", "industry", 1.0, 0.30, 0.10, 0.9, score=90 - i) for i in range(10)]
    with pytest.raises(ValueError, match="valid keys: auto"):
        option_for(make_selection(rows), "industry", 10)
