"""Display helpers shared by the CLI and the Streamlit app."""

import math

import pandas as pd
import pytest

from comps.calc.multiples import MULTIPLE_SPECS, build_comps
from comps.ui.view import (
    CANDIDATE_COLUMNS,
    N_LABEL,
    PREMIUM_LABEL,
    DISCOUNT_FILL_CSS,
    STAT_INDEX,
    candidates_frame,
    chosen_from_editor,
    ev_bridge_frame,
    flags_list,
    fmt_m,
    fmt_pct,
    fmt_x,
    DISCOUNT_CSS,
    NM_CSS,
    OUTLIER_CSS,
    PREMIUM_CSS,
    implied_css,
    implied_frame,
    multiples_css,
    multiples_frame,
    parse_tickers,
)
from tests.conftest import make_company
from tests.test_select import run as run_selection


@pytest.fixture
def result():
    peers = [
        make_company("A"),                                    # EV 1,250 / EBITDA 250 = 5.0x
        make_company("B", ebitda_ltm=125.0),                  # 10.0x
        make_company("NEG", ebitda_ltm=-50.0),                # NM (negative EBITDA)
        make_company("OUT", ebitda_ltm=10.0),                 # 125x > 50x cap -> outlier
    ]
    return build_comps(peers, make_company("TGT", ebitda_ltm=200.0))


# --- inputs / formatting ------------------------------------------------------------------------

def test_parse_tickers():
    assert parse_tickers(" mc.pa, RMS.PA  cfr.sw;KER.PA,,mc.pa ") == ["MC.PA", "RMS.PA", "CFR.SW", "KER.PA"]
    assert parse_tickers("") == [] and parse_tickers(None) == []


def test_formatters():
    assert fmt_m(1_234_567_890) == "1,234.6"
    assert fmt_m(-2_500_000) == "(2.5)"
    assert fmt_m(None) == "n/a" and fmt_m(float("nan")) == "n/a"
    assert fmt_x(12.345) == "12.3x" and fmt_x(None) == "NM" and fmt_x(float("nan")) == "NM"
    assert fmt_pct(0.1234) == "12.3%" and fmt_pct(None) == "n/a"


# --- peer selection table -----------------------------------------------------------------------

def test_candidates_frame_ticks_top_n_first():
    sel = run_selection()
    df = candidates_frame(sel, 3)
    assert list(df.columns) == CANDIDATE_COLUMNS
    assert len(df) == len(sel.candidates)                       # every candidate is shown
    assert df["Use"].tolist()[:3] == [True] * 3 and not df["Use"].iloc[3:].any()
    assert df["Ticker"].tolist()[:3] == list(sel.top(3).index)
    assert chosen_from_editor(df) == list(sel.top(3).index)
    aut1 = df.set_index("Ticker").loc["AUT1"]
    # identical twin, no description vectors in this test: full marks except the business component
    assert aut1["Rev. growth"] == pytest.approx(10.0)
    assert aut1["Score"] == pytest.approx(100.0 - sel.config.weights.business)


def test_candidates_frame_keeps_user_choice():
    sel = run_selection()
    pick = [t for t in sel.candidates.index][-2:]
    df = candidates_frame(sel, 3, chosen=pick + ["NOT_A_CANDIDATE"])
    assert chosen_from_editor(df) == pick
    assert df["Ticker"].tolist()[:2] == pick                    # ticked rows first


def test_chosen_from_editor_after_untick():
    df = pd.DataFrame({"Use": [True, False, True, None], "Ticker": ["A", "B", "C", "D"]})
    assert chosen_from_editor(df) == ["A", "C"]
    assert chosen_from_editor(pd.DataFrame(columns=["Use", "Ticker"])) == []


# --- comps tables -------------------------------------------------------------------------------

def test_multiples_frame_layout(result):
    df = multiples_frame(result)
    assert list(df.index) == ["A", "B", "NEG", "OUT"] + STAT_INDEX + ["TGT (target)", PREMIUM_LABEL]
    assert df.index.is_unique
    col = "EV / LTM EBITDA"
    assert df.loc["A", col] == "5.0x" and df.loc["B", col] == "10.0x"
    assert df.loc["NEG", col] == "NM"
    assert df.loc["OUT", col] == "125.0x*"                      # outlier marked
    # stats exclude NM and the outlier: only 5.0x and 10.0x
    assert df.loc["Median", col] == "7.5x" and df.loc["Max", col] == "10.0x"
    assert df.loc[N_LABEL, col] == "2"
    assert df.loc["TGT (target)", col] == "6.2x"                # 1,250 / 200
    assert df.loc["A", "EV (USDm)"] == fmt_m(1250.0)
    assert df.loc["Median", "EV / NTM EBITDA"] == "NM"          # no NTM EBITDA anywhere


def test_multiples_frame_matches_stats(result):
    df = multiples_frame(result)
    for s in MULTIPLE_SPECS:
        st = result.stats[s.key]
        assert df.loc["25th percentile", s.label] == fmt_x(st.p25)
        assert df.loc["Mean", s.label] == fmt_x(st.mean)


def test_ev_bridge_frame(result):
    df = ev_bridge_frame(result)
    assert list(df.index)[-1] == "TGT (target)"
    row = df.loc["A"]
    assert [row["Market cap"], row["+ Total debt"], row["+ Preferred"], row["+ Minority int."], row["- Cash"],
            row["= EV"]] == [fmt_m(v) for v in (1000.0, 300.0, 10.0, 40.0, 100.0, 1250.0)]
    assert row["Data date"] == "2026-12-11" and row["FYE"] == "December"


def test_implied_frame(result):
    df = implied_frame(result)
    iv = result.implied["ev_ebitda_ltm"]
    row = df.loc["EV / LTM EBITDA"]
    assert row["25th pct"] == fmt_x(iv.low.multiple) and row["Median"] == "7.5x"
    assert row["Price @ median (USD)"] == f"{iv.mid.share_price_local:,.2f}"
    up = iv.mid.share_price_local / 10.0 - 1
    assert row["Upside / (downside) @ median"] == fmt_pct(up)
    assert df.loc["EV / NTM EBITDA", "Price @ median (USD)"] == "NM"
    assert "NM (" in df.loc["EV / NTM EBITDA", "Upside / (downside) @ median"]


def test_implied_frame_without_target():
    res = build_comps([make_company("A"), make_company("B")])
    assert implied_frame(res).empty


def test_flags_list(result):
    notes = flags_list(result, {"GONE": "no data"})
    assert any(n.startswith("OUT:") and "outlier cap" in n for n in notes)
    assert notes[-1] == "GONE: dropped (no data)"


def test_no_nan_strings_anywhere(result):
    for df in (multiples_frame(result), ev_bridge_frame(result), implied_frame(result)):
        text = " ".join(map(str, df.to_numpy().ravel()))
        assert "nan" not in text.lower() and "none" not in text.lower()
        assert not any(isinstance(v, float) and math.isnan(v) for v in df.to_numpy().ravel())


# --- shareable links ----------------------------------------------------------------------------

from comps.ui.view import LINK_DEFAULTS, link_query, parse_link  # noqa: E402

REGIONS = ("Global", "Europe", "North America", "Asia", "Same country")
CCYS = ["USD", "EUR", "CHF"]


def test_parse_link_full():
    q = {"ticker": "race.mi", "peers": "8", "band": "0.2,5", "region": "europe", "ccy": "eur",
         "leases": "0", "build": "1"}
    assert parse_link(q, REGIONS, CCYS) == {"ticker": "RACE.MI", "n_peers": 8, "band": (0.2, 5.0),
                                            "region": "Europe", "currency": "EUR", "leases": False, "build": True,
                                            "set": "default"}


def test_parse_link_bad_values_fall_back_to_defaults():
    q = {"peers": "lots", "band": "5,0.2", "region": "Mars", "ccy": "XXX", "build": "maybe"}
    assert parse_link(q, REGIONS, CCYS) == LINK_DEFAULTS
    assert parse_link({}, REGIONS, CCYS) == LINK_DEFAULTS
    assert parse_link({"peers": "99"}, REGIONS, CCYS)["n_peers"] == 25          # clamped
    assert parse_link({"ticker": ["AAPL", "MSFT"]}, REGIONS, CCYS)["ticker"] == "AAPL"


def test_link_round_trip():
    q = link_query("NESN.SW", 6, (0.25, 4.0), "Europe", "CHF", leases=False, build=True)
    assert q == {"ticker": "NESN.SW", "peers": "6", "band": "0.25,4", "region": "Europe", "ccy": "CHF",
                 "leases": "0", "build": "1"}
    back = parse_link(q, REGIONS, ["CHF"])
    assert (back["ticker"], back["n_peers"], back["band"], back["region"], back["currency"], back["leases"],
            back["build"]) == ("NESN.SW", 6, (0.25, 4.0), "Europe", "CHF", False, True)


def test_web_colours_match_excel_meaning(result):
    df = multiples_frame(result)
    css = multiples_css(result, df)
    col = "EV / LTM EBITDA"
    assert css.at["NEG", col] == NM_CSS                       # NM grey italic
    assert css.at["OUT", col] == OUTLIER_CSS                  # 125x above cap: amber
    assert css.at["A", col] == ""
    # target 1,250 / 200 = 6.25x vs peer median 7.5x -> discount (green)
    assert css.at["TGT (target)", col] == DISCOUNT_CSS
    imp = implied_frame(result)
    icss = implied_css(imp)
    up = [c for c in imp.columns if c.startswith("Upside")][0]
    for idx in imp.index:
        v = imp.at[idx, up]
        assert icss.at[idx, up] == (NM_CSS if v.startswith("NM") else PREMIUM_CSS if v.startswith("-")
                                    else DISCOUNT_CSS)
    # premium row: 6.25x vs 7.5x median = (16.7%) discount, green fill
    assert multiples_frame(result).at[PREMIUM_LABEL, col] == "(16.7%)"
    assert css.at[PREMIUM_LABEL, col] == DISCOUNT_FILL_CSS


# --- peer sets, links and comparability text (D-058, D-059) ---------------------------------------------------

def test_link_keeps_any_set_word_and_writes_it_back():
    from comps.ui.view import link_query, parse_link

    regions, ccys = ("Global",), ["USD"]
    assert parse_link({"ticker": "A", "set": "Industry"}, regions, ccys)["set"] == "industry"
    assert parse_link({"ticker": "A", "set": "profile"}, regions, ccys)["set"] == "profile"
    assert parse_link({"ticker": "A", "set": "PROFILE"}, regions, ccys)["set"] == "profile"
    assert parse_link({"ticker": "A", "set": "x y;drop"}, regions, ccys)["set"] == "x-y-drop"
    assert parse_link({"ticker": "A"}, regions, ccys)["set"] == "default"
    assert parse_link({"ticker": "A", "set": "  "}, regions, ccys)["set"] == "default"


def test_link_keeps_odd_set_values_in_a_safe_form_so_the_app_can_say_so():
    import re

    from comps.ui.view import parse_link

    for raw in ("Ünïcode", "-auto", "<script>alert(1)</script>", "1", "x" * 400, "[a](javascript:alert(1))",
                "a`b*c|d"):
        got = parse_link({"ticker": "A", "set": raw}, ("Global",), ["USD"])["set"]
        assert got != "default" and re.fullmatch(r"[a-z0-9_-]{1,20}", got), (raw, got)
    assert parse_link({"ticker": "A", "set": "x" * 400}, ("Global",), ["USD"])["set"] == "x" * 20
    assert parse_link({"ticker": "A", "set": "-auto"}, ("Global",), ["USD"])["set"] == "-auto"
    q = link_query("A", 10, (0.1, 10.0), "Global", "USD", True, False, "industry")
    assert q["set"] == "industry" and "set" not in link_query("A", 10, (0.1, 10.0), "Global", "USD", True, False)


def test_set_choices_order_and_labels():
    from comps.pipeline import AUTO_SET_LABEL
    from comps.ui.view import set_choices
    from tests.test_pipeline import INDUSTRY_LABEL, PROFILE_LABEL

    class O:
        def __init__(self, key, label):
            self.key, self.label = key, label

    got = set_choices([O("industry", INDUSTRY_LABEL), O("profile", PROFILE_LABEL)], "Hand-picked (curated)")
    assert list(got.items()) == [(AUTO_SET_LABEL, "auto"), (INDUSTRY_LABEL, "industry"), (PROFILE_LABEL, "profile"),
                                 ("Hand-picked (curated)", "curated")]
    assert list(set_choices([])) == [AUTO_SET_LABEL]


def test_comparability_text_and_banner():
    from comps.calc.comparability import CAUTION, OK, ComparabilityCheck, Finding
    from comps.ui.view import banner_markdown, comparability_text

    f = Finding("margin", "EBITDA margin", 0.3, 0.1, 20.0, CAUTION, "Margin 30% vs peers 10%")
    caution = ComparabilityCheck(CAUTION, (f,), alternatives=("Same industry, closest size",))
    text = comparability_text(caution, ["--peer-set industry  (Same industry, closest size)"])
    assert text.startswith("COMPARABILITY: CAUTION\n") and "Margin 30% vs peers 10%" in text
    assert text.endswith("Other peer sets to try: --peer-set industry  (Same industry, closest size)")
    assert "Other peer sets are available" not in text            # the CLI names flags, not labels
    md = banner_markdown(caution)
    assert "\n\n- Margin 30% vs peers 10%" in md and "Other peer sets are available: Same industry" in md
    ok = comparability_text(ComparabilityCheck(OK, ()), ["--peer-set industry"])
    assert ok.startswith("COMPARABILITY: OK\n  ") and "--peer-set" not in ok
