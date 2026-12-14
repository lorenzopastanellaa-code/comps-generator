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
    visible_specs,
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
    assert "EV / NTM EBITDA" not in df.columns                  # NM for every company: not shown


def test_multiples_frame_matches_stats(result):
    df = multiples_frame(result)
    for s in visible_specs(result):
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
    assert "EV / NTM EBITDA" not in df.index                    # hidden multiples have no row
    assert list(df.index) == [s.label for s in visible_specs(result)]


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


# --- multiples that are NM for every company are hidden ------------------------------------------------

from comps.calc.comparability import CAUTION, OK, POOR, ComparabilityCheck, Finding  # noqa: E402
from comps.calc.target_price import LeftOut, TargetPrice, target_price  # noqa: E402
from comps.ui.view import (  # noqa: E402
    cell_notes,
    cross_check_text,
    hidden_note,
    table_footnotes,
    target_price_frame,
    target_price_text,
)

NTM_PAIR_NOTE = ("Not shown: EV / NTM EBITDA and EV / NTM EBIT. The data source has no consensus EBITDA or EBIT "
                 "estimates, so these multiples are not meaningful for any company in the table.")


def test_visible_specs_and_hidden_note(result):
    assert [s.key for s in visible_specs(result)] == [
        k for k in (s.key for s in MULTIPLE_SPECS) if k not in ("ev_ebitda_ntm", "ev_ebit_ntm")]
    assert hidden_note(result) == NTM_PAIR_NOTE


def test_frames_have_no_hidden_columns(result):
    df = multiples_frame(result)
    labels = [s.label for s in visible_specs(result)]
    assert list(df.columns)[4:] == labels
    assert list(multiples_css(result, df).columns) == list(df.columns)
    assert not any(c.startswith("EV / NTM EBIT") for c in df.columns)
    assert list(implied_frame(result).index) == labels


def test_a_column_one_company_has_is_kept():
    peers = [make_company("A"), make_company("B", ebitda_ntm=240.0), make_company("C")]
    res = build_comps(peers, make_company("TGT"))
    assert "ev_ebitda_ntm" in [s.key for s in visible_specs(res)]
    assert "EV / NTM EBITDA" in multiples_frame(res).columns
    assert hidden_note(res) == "Not shown: EV / NTM EBIT. " + NTM_PAIR_NOTE.split(". ", 1)[1]
    # the target alone having the figure is enough as well
    res = build_comps([make_company("A"), make_company("B")], make_company("TGT", ebit_ntm=130.0))
    assert "ev_ebit_ntm" in [s.key for s in visible_specs(res)]


def test_hidden_note_none_and_generic_wording():
    full = [make_company(t, ebitda_ntm=240.0, ebit_ntm=120.0) for t in ("A", "B")]
    assert hidden_note(build_comps(full, make_company("TGT", ebitda_ntm=240.0, ebit_ntm=120.0))) is None
    # a hidden multiple outside the NTM EBITDA / EBIT pair gets the generic sentence
    no_pe = [make_company(t, ebitda_ntm=240.0, ebit_ntm=120.0, net_income_ntm=None) for t in ("A", "B")]
    res = build_comps(no_pe, make_company("TGT", ebitda_ntm=240.0, ebit_ntm=120.0, net_income_ntm=None))
    assert hidden_note(res) == ("Not shown: P / E NTM. No company in the table has the data for these multiples.")


# --- footnotes and hover notes --------------------------------------------------------------------------

@pytest.fixture
def flagged():
    peers = [
        make_company("A"), make_company("B", ebitda_ltm=125.0),
        # minorities hold 40% of market cap (book) and take half of the net income -> holding structure
        make_company("HOLD", minority_interest=400.0, minority_income_share=0.5, revenue_ltm=2000.0),
        # NTM revenue 2x LTM with no reported growth to explain it -> NTM consensus on a different basis
        make_company("NTMX", revenue_ntm=2500.0),
        make_company("OUT", ebitda_ltm=10.0),
    ]
    return build_comps(peers, make_company("TGT"))


def test_footnotes_for_holding_and_ntm_basis(flagged):
    letters, lines = table_footnotes(flagged)
    assert set(letters) == {"HOLD", "NTMX", "OUT"}
    assert [ln[:4] for ln in lines] == ["(a) ", "(b) ", "(c) "]       # lettered in table order, one per flagged company
    hold = next(ln for ln in lines if "HOLD Corp" in ln)
    assert "holding structure: minority shareholders took 50%" in hold
    assert "EV counts the minorities at book value, so EV multiples are understated (†)" in hold
    ntm = next(ln for ln in lines if "NTMX Corp" in ln)
    assert "(§); P/E NTM still counts" in ntm and "2.0x LTM revenue" in ntm
    assert "different basis from the accounts" in ntm
    assert any("OUT Corp" in ln and "above the outlier cap" in ln for ln in lines)
    df = multiples_frame(flagged)
    assert df.loc["HOLD", "Company"].endswith(letters["HOLD"])


def test_captive_finance_footnote_keeps_its_wording():
    from comps.calc.multiples import CompsConfig
    cfg = CompsConfig(ev_stats_exclusions={"CAP": "Acme Credit"})
    res = build_comps([make_company("CAP"), make_company("B"), make_company("C")], make_company("TGT"), cfg)
    _, lines = table_footnotes(res)
    assert any("captive finance (Acme Credit): EV includes the finance arm's debt, so EV multiples are "
               "overstated (†)" in ln for ln in lines)


def test_cell_notes(flagged):
    notes = cell_notes(flagged)
    cap = flagged.config.outlier_caps["EV/EBITDA"]
    assert notes[("OUT", "EV / LTM EBITDA")] == f"Left out of the statistics: above the {cap:.1f}x outlier cap"
    assert notes[("HOLD", "EV / LTM EBITDA")] == "Left out of the statistics: holding structure"
    assert notes[("NTMX", "EV / NTM Revenue")] == ("Left out of the statistics: NTM consensus on a different "
                                                   "basis")
    assert ("HOLD", "P / E LTM") not in notes and ("A", "EV / LTM EBITDA") not in notes
    assert not any(col in ("EV / NTM EBITDA", "EV / NTM EBIT") for _, col in notes)   # hidden multiples
    # every key is a real cell of the frame
    df = multiples_frame(flagged)
    assert all(r in df.index and c in df.columns for r, c in notes)


def test_cell_notes_captive_finance_names_the_arm():
    from comps.calc.multiples import CompsConfig
    cfg = CompsConfig(ev_stats_exclusions={"CAP": "Acme Credit"})
    res = build_comps([make_company("CAP"), make_company("B"), make_company("C")], make_company("TGT"), cfg)
    assert cell_notes(res)[("CAP", "EV / LTM EBITDA")] == ("Left out of the statistics: captive finance "
                                                           "(Acme Credit)")


# --- peer-implied target price --------------------------------------------------------------------------

@pytest.fixture
def tp_result():
    peers = [make_company("A"), make_company("B", ebitda_ltm=125.0), make_company("C", ebitda_ltm=200.0),
             make_company("D", ebitda_ltm=300.0)]
    return build_comps(peers, make_company("TGT", ebitda_ltm=200.0))


def test_target_price_frame(tp_result):
    tp = target_price(tp_result)
    df = target_price_frame(tp)
    assert list(df.columns) == ["Weight", "Low (USD)", "Mid (USD)", "High (USD)", "Status"]
    n = len(tp.used)
    assert list(df.index[:n]) == [line.label for line in tp.used]            # used first, in spec order
    assert list(df.index[n:]) == [lo.label for lo in tp.left_out]
    first = df.iloc[0]
    assert first["Weight"] == f"{tp.used[0].weight:.0%}" and first["Status"] == "used"
    assert first["Mid (USD)"] == f"{tp.used[0].mid:,.2f}"
    out = df.loc["EV / NTM EBITDA"]
    assert out["Weight"] == "–" and out["Mid (USD)"] == "–" and out["Status"].startswith("left out: ")


def _tp(**kw):
    base = dict(currency="GBP", current=50.98, low=41.87, mid=65.72, high=86.84, used=(), left_out=())
    base.update(kw)
    return TargetPrice(**base)


def _check(level):
    f = Finding("margin", "EBITDA margin", 0.3, 0.1, 20.0, level, "Margin 30% vs peers 10%")
    return ComparabilityCheck(level, (f,) if level != OK else ())


def test_target_price_text_valid(tp_result):
    tp = target_price(tp_result)
    text = target_price_text(tp)
    lines = text.splitlines()
    assert lines[0] == "TARGET PRICE (peer-implied; not a forecast or a recommendation)"
    assert lines[1].startswith(f"  Peer-implied price: {tp.mid:,.2f} USD   (current 10.00, downside (")
    assert lines[2] == (f"  Range: low {tp.low:,.2f} / mid {tp.mid:,.2f} / high {tp.high:,.2f}   "
                        f"(peers' 25th percentile / median / 75th percentile multiples)")
    assert lines[3] == f"  Weights: {tp.weights_text()}"
    assert lines[4].startswith("  Left out: EV / NTM EBITDA (not meaningful (target NTM EBITDA not available))")
    assert "Comparability" not in text
    assert lines[-1] == ("  This is the price at which the target would trade on its peers' multiples. "
                         "Educational, not investment advice.")


def test_target_price_text_downside_uses_brackets():
    text = target_price_text(_tp(current=80.0))
    assert "(current 80.00, downside (17.8%))" in text
    assert "(current 50.98, upside 28.9%)" in target_price_text(_tp())
    assert "Left out: none" in target_price_text(_tp())


def test_target_price_text_comparability_line_only_for_caution_or_poor():
    assert "Comparability" not in target_price_text(_tp(), None)
    assert "Comparability" not in target_price_text(_tp(), _check(OK))
    caution = target_price_text(_tp(), _check(CAUTION))
    assert f"  Comparability: CAUTION. {_check(CAUTION).headline}" in caution
    assert "  Comparability: POOR. " in target_price_text(_tp(), _check(POOR))
    # the line sits between "Left out" and the closing sentence
    lines = caution.splitlines()
    assert lines[-2].startswith("  Comparability") and lines[-3].startswith("  Left out")


def test_target_price_text_invalid():
    tp = _tp(low=None, mid=None, high=None,
             left_out=(LeftOut("pe_ltm", "P / E LTM", "not meaningful (x)"),))
    lines = target_price_text(tp).splitlines()
    assert lines == ["TARGET PRICE (peer-implied; not a forecast or a recommendation)",
                     "  Peer-implied price: NM (no multiple gives a valid price)",
                     "  Left out: P / E LTM (not meaningful (x))",
                     "  This is the price at which the target would trade on its peers' multiples. "
                     "Educational, not investment advice."]


def test_cross_check_text(tp_result):
    s = tp_result.sanity
    text = cross_check_text(tp_result)
    assert text.startswith("Cross-check used by the comparability check: median across all multiples of the "
                           f"price at the peer median = {s.central_price:,.2f} ({s.gap:+.0%} vs market). ")
    assert text.endswith("It is not the target price: that one is a weighted average over the multiples "
                         "listed as used.")
    no_target = build_comps([make_company("A"), make_company("B")])
    assert cross_check_text(no_target) is None


# --- stored summary, examples, screen-fit sentence -------------------------------------------------------

import json  # noqa: E402
import re  # noqa: E402

from comps.ui.view import DEFAULT_TICKER, EXAMPLES, screen_fit_text, summary_dict  # noqa: E402


def test_summary_dict_numbers_equal_the_result_and_the_target_price(tp_result):
    tp = target_price(tp_result)
    check = _check(CAUTION)
    s = summary_dict(tp_result, tp, "2026-12-14", check)
    st = tp_result.stats["ev_ebitda_ltm"]
    assert set(s) == {"ticker", "name", "short_name", "as_of", "currency", "n_peers", "median_ev_ebitda",
                      "p25_ev_ebitda", "p75_ev_ebitda", "target_ev_ebitda", "premium", "peers", "target_price",
                      "comparability"}
    assert (s["ticker"], s["name"], s["as_of"], s["currency"]) == ("TGT", "TGT Corp", "2026-12-14", "USD")
    assert s["short_name"] == "Tgt"                                          # the company name without its legal suffix
    assert (s["n_peers"], s["median_ev_ebitda"], s["p25_ev_ebitda"], s["p75_ev_ebitda"]) == (
        st.n, st.median, st.p25, st.p75)
    assert s["target_ev_ebitda"] == tp_result.target.multiples["ev_ebitda_ltm"].value == pytest.approx(6.25)
    assert s["premium"] == pytest.approx(6.25 / st.median - 1)
    assert [p["ticker"] for p in s["peers"]] == [cc.ticker for cc in tp_result.peers]
    assert [p["ev_ebitda"] for p in s["peers"]] == [cc.multiples["ev_ebitda_ltm"].value for cc in tp_result.peers]
    assert all(p["in_stats"] is True for p in s["peers"])
    assert s["target_price"] == {"currency": "USD", "current": tp.current, "low": tp.low, "mid": tp.mid,
                                 "high": tp.high, "upside": tp.upside, "weights": tp.weights_text()}
    assert s["comparability"] == "caution"


def test_summary_dict_is_json_serialisable_and_survives_a_round_trip(tp_result):
    s = summary_dict(tp_result, target_price(tp_result), "2026-12-14")
    assert s["comparability"] is None                                       # no check given
    assert json.loads(json.dumps(s)) == s
    assert all(not isinstance(v, float) or math.isfinite(v) for v in s.values())


def test_summary_dict_marks_peers_left_out_of_the_statistics():
    peers = [make_company("A"), make_company("B", ebitda_ltm=125.0), make_company("C"),
             make_company("OUT", ebitda_ltm=10.0), make_company("NEG", ebitda_ltm=-50.0)]
    res = build_comps(peers, make_company("TGT"))
    s = summary_dict(res, target_price(res), "2026-12-14")
    by = {p["ticker"]: p for p in s["peers"]}
    assert by["OUT"]["ev_ebitda"] == pytest.approx(125.0) and by["OUT"]["in_stats"] is False     # above the cap
    assert by["NEG"]["ev_ebitda"] is None and by["NEG"]["in_stats"] is False                     # NM
    assert by["A"]["in_stats"] is True and s["n_peers"] == 3
    json.dumps(s)                                                           # None stays valid JSON (null)


def test_examples_are_six_distinct_companies_with_ticker_shaped_symbols():
    assert len(EXAMPLES) == 6
    labels, tickers = [e[0] for e in EXAMPLES], [e[1] for e in EXAMPLES]
    assert len(set(labels)) == 6 and len(set(tickers)) == 6
    assert all(label.strip() for label in labels)
    assert all(re.fullmatch(r"[A-Z0-9&]{1,8}(\.[A-Z]{1,3})?", t) for t in tickers), tickers
    assert DEFAULT_TICKER in tickers


def test_screen_fit_text_names_related_peers_the_user_kept():
    sel = run_selection()
    peers = list(sel.top(4).index)
    plain_text = screen_fit_text(sel, peers)
    assert "Not independent of the target" not in plain_text
    sel.related = {peers[0]: "listed subsidiary of the target", "ELSEWHERE": "parent of the target"}
    text = screen_fit_text(sel, peers)
    assert text.endswith(f" Not independent of the target: {peers[0]} (listed subsidiary of the target).")
    assert text.startswith(plain_text.rstrip("."))                           # the margins-and-growth part is unchanged
    assert "ELSEWHERE" not in text                                           # not in the chosen peers: not mentioned
    assert "Not independent" not in screen_fit_text(sel, [p for p in peers if p != peers[0]])


def test_screen_fit_text_joins_several_related_peers():
    sel = run_selection()
    a, b = list(sel.top(4).index)[:2]
    sel.related = {a: "parent of the target", b: "listed subsidiary of the target"}
    assert screen_fit_text(sel, [a, b]).endswith(
        f" Not independent of the target: {a} (parent of the target); {b} (listed subsidiary of the target).")
