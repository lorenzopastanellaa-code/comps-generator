"""Interactive charts: grouping, numbers equal the tables, NM handling, stability, colours (offline)."""

import json
import re
from types import SimpleNamespace

import pytest

from comps.calc.multiples import MULTIPLE_SPECS, build_comps
from comps.ui import charts, tokens
from comps.ui.charts import (
    PLOTLY_CONFIG,
    clicked_ticker,
    football_field,
    multiples_strip,
    valuation_scatter,
)
from comps.ui.view import fmt_x, implied_frame
from tests.conftest import make_company


def _peers():
    return [
        make_company("A", market_cap=1000.0),                       # EV/EBITDA 5.0x
        make_company("B", ebitda_ltm=125.0, market_cap=4000.0),     # 10.0x
        make_company("C", ebitda_ltm=100.0, market_cap=2000.0),
        make_company("NEG", ebitda_ltm=-50.0),                      # NM
        make_company("OUT", ebitda_ltm=10.0),                       # 125x > cap
    ]


@pytest.fixture
def result():
    return build_comps(_peers(), make_company("TGT", ebitda_ltm=200.0, name="Target Ltd"))


def _trace(fig, name):
    return next(t for t in fig.data if t.name == name)


def _tickers(trace):
    return [cd[0] for cd in trace.customdata]


# --- scatter -------------------------------------------------------------------------------------

def test_scatter_builds_and_config(result):
    fig = valuation_scatter(result)
    assert fig.layout.height == 420
    assert PLOTLY_CONFIG["displayModeBar"] is False and PLOTLY_CONFIG["responsive"] is True
    assert PLOTLY_CONFIG["scrollZoom"] is False
    assert fig.layout.paper_bgcolor == "rgba(0,0,0,0)" and fig.layout.plot_bgcolor == "rgba(0,0,0,0)"


def test_scatter_grouping_matches_in_stats(result):
    fig = valuation_scatter(result)
    assert [t.name for t in fig.data] == ["Peers", "Left out of statistics", "Target"]
    assert _tickers(fig.data[0]) == [cc.ticker for cc in result.peers if cc.multiples["ev_ebitda_ltm"].in_stats]
    assert _tickers(fig.data[1]) == ["OUT"]
    assert _tickers(fig.data[2]) == ["TGT"]


def test_scatter_colours_per_group(result):
    fig = valuation_scatter(result)
    assert fig.data[1].marker.line.color == tokens.AMBER and fig.data[1].marker.color == "rgba(0,0,0,0)"
    assert fig.data[2].marker.color == tokens.ACCENT
    assert fig.data[0].marker.line.color == tokens.PEER


def test_scatter_customdata_first_is_ticker(result):
    fig = valuation_scatter(result)
    known = {cc.ticker for cc in result.peers} | {"TGT"}
    for t in fig.data:
        for cd in t.customdata:
            assert cd[0] in known


def test_scatter_median_line_equals_stats(result):
    fig = valuation_scatter(result)
    med = result.stats["ev_ebitda_ltm"].median
    assert [s.y0 for s in fig.layout.shapes] == [med]
    assert fmt_x(med) in fig.layout.annotations[0].text
    assert fig.layout.annotations[0].text.startswith("Peer median ")


def test_scatter_nm_and_missing_x_omitted(result):
    fig = valuation_scatter(result)
    assert fig.layout.meta["omitted"] == ["NEG"]
    peers = _peers() + [make_company("NOREV", revenue_ltm=None)]
    fig2 = valuation_scatter(build_comps(peers, make_company("TGT", ebitda_ltm=200.0)))
    assert set(fig2.layout.meta["omitted"]) == {"NEG", "NOREV"}


def test_scatter_growth_with_missing_ntm_revenue():
    peers = [make_company("A"), make_company("B", revenue_ntm=None), make_company("C", ebitda_ltm=125.0)]
    fig = valuation_scatter(build_comps(peers, make_company("TGT")), x="growth")
    assert fig.layout.meta["omitted"] == ["B"]
    # NTM growth = 1375 / 1250 - 1 = 10%
    assert _trace(fig, "Target").x[0] == pytest.approx(0.10)
    assert fig.layout.xaxis.title.text == "Revenue growth (NTM)"


def test_scatter_margin_value_and_bad_x(result):
    fig = valuation_scatter(result)
    assert _trace(fig, "Target").x[0] == pytest.approx(200.0 / 1250.0)
    with pytest.raises(ValueError):
        valuation_scatter(result, x="size")


def test_scatter_bubble_area_tracks_market_cap_with_floor(result):
    t = _trace(valuation_scatter(result), "Peers")
    sizes = dict(zip(_tickers(t), t.marker.size))
    assert min(sizes.values()) >= 12
    assert sizes["B"] > sizes["C"] > sizes["A"] or sizes["B"] > sizes["A"]    # bigger cap, bigger bubble


def test_scatter_outlier_pinned_but_true_value_in_hover():
    peers = [make_company("A"), make_company("B", ebitda_ltm=125.0), make_company("OUT", ebitda_ltm=5.0)]
    fig = valuation_scatter(build_comps(peers, make_company("TGT", ebitda_ltm=200.0)))
    out = _trace(fig, "Left out of statistics")
    assert out.y[0] <= fig.layout.yaxis.range[1]
    assert "250.0x" in out.customdata[0][1] and "outlier cap" in out.customdata[0][1]


def test_scatter_stable_traces_between_peer_sets(result):
    other = build_comps([make_company("A"), make_company("B", ebitda_ltm=125.0)], make_company("TGT"))
    a, b = valuation_scatter(result), valuation_scatter(other)
    assert [t.name for t in a.data] == [t.name for t in b.data] and len(a.data) == len(b.data) == 3
    assert len(_trace(b, "Left out of statistics").x) == 0


def test_scatter_without_target():
    fig = valuation_scatter(build_comps(_peers()))
    assert len(fig.data) == 3 and len(_trace(fig, "Target").x) == 0


def test_scatter_hover_style_and_labels(result):
    fig = valuation_scatter(result)
    hl = fig.layout.hoverlabel
    assert hl.bgcolor == tokens.SURFACE_2 and hl.bordercolor == tokens.BORDER_STRONG
    assert "Target Ltd" in _trace(fig, "Target").customdata[0][1]
    assert "USD m" in _trace(fig, "Target").customdata[0][1]
    assert fig.layout.yaxis.title.text == "EV / LTM EBITDA"


# --- strip ---------------------------------------------------------------------------------------

def test_strip_skips_all_nm_multiples(result):
    fig = multiples_strip(result)
    keys = fig.layout.meta["keys"]
    assert "ev_ebitda_ntm" not in keys and "ev_ebit_ntm" not in keys
    assert keys == [s.key for s in MULTIPLE_SPECS if s.key not in ("ev_ebitda_ntm", "ev_ebit_ntm")]
    assert len(fig.layout.annotations) == len(keys)
    assert fig.layout.height == 64 * len(keys) + 16


def test_strip_none_when_nothing_to_draw():
    peers = [make_company("A", revenue_ltm=None, ebitda_ltm=None, ebit_ltm=None, net_income_ltm=None,
                          revenue_ntm=None, net_income_ntm=None)]
    assert multiples_strip(build_comps(peers)) is None


def test_strip_band_median_and_target(result):
    fig = multiples_strip(result)
    st = result.stats["ev_ebitda_ltm"]
    i = fig.layout.meta["keys"].index("ev_ebitda_ltm")
    band = fig.layout.shapes[i]
    assert (band.x0, band.x1) == (st.p25, st.p75)
    medians = [t for t in fig.data if t.name == "Median"]
    assert medians[i].x[0] == st.median
    targets = [t for t in fig.data if t.name == "Target"]
    assert targets[i].x[0] == result.target.multiples["ev_ebitda_ltm"].value
    assert targets[i].text[0] == fmt_x(targets[i].x[0])


def test_strip_clamps_outlier_to_edge(result):
    fig = multiples_strip(result)
    i = fig.layout.meta["keys"].index("ev_ebitda_ltm")
    hi = fig.layout[f"xaxis{i + 1}" if i else "xaxis"].range[1]
    left = [t for t in fig.data if t.name == "Left out"][i]
    assert left.x[0] < hi and "125.0x" in left.customdata[0][1]


# --- football field ------------------------------------------------------------------------------

def test_football_bars_equal_implied_prices(result):
    fig = football_field(result)
    bar = fig.data[0]
    keys = [s.key for s in MULTIPLE_SPECS if result.implied[s.key].mid is not None]
    assert list(bar.y) == [next(s.label for s in MULTIPLE_SPECS if s.key == k) for k in keys]
    for k, base, width in zip(keys, bar.base, bar.x):
        iv = result.implied[k]
        assert base == pytest.approx(iv.low.share_price_local)
        assert base + width == pytest.approx(iv.high.share_price_local)
    for k, mid in zip(keys, fig.data[1].x):
        assert mid == pytest.approx(result.implied[k].mid.share_price_local)
    assert fig.layout.yaxis.autorange == "reversed"


def test_football_current_price_line_matches_implied_frame(result):
    fig = football_field(result)
    df = implied_frame(result)
    shown = float(df.iloc[0]["Current price (USD)"].replace(",", ""))
    assert fig.layout.shapes[0].x0 == pytest.approx(shown, abs=0.005)
    assert fig.layout.annotations[0].text == f"Current {shown:,.2f} USD"


def test_football_uses_local_currency_when_converted():
    from datetime import date

    from comps.data.models import FxInfo
    fx = FxInfo("USD", date(2026, 12, 11), "GBP", "GBP", "GBP", 1.25, 1.25, 1.25, (date(2026, 12, 11),), "test")
    tgt = make_company("TGT", ebitda_ltm=200.0, fx=fx, price=12.5)
    fig = football_field(build_comps(_peers(), tgt))
    assert fig.layout.shapes[0].x0 == pytest.approx(10.0)          # 12.5 USD / 1.25 = 10.00 GBP
    assert fig.layout.annotations[0].text == "Current 10.00 GBP"


def test_football_big_prices_use_no_decimals():
    tgt = make_company("TGT", price=4512.0, shares_outstanding=1.0, market_cap=4512.0)
    peers = [make_company("A", price=4512.0, shares_outstanding=1.0, market_cap=4512.0)]
    fig = football_field(build_comps(peers, tgt))
    assert fig is not None
    ranges = [a.text for a in fig.layout.annotations if " – " in a.text]      # "low – high" row captions
    assert ranges and all("." not in s for s in ranges)
    assert fig.layout.annotations[0].text == "Current 4,512.00 USD"


def test_football_non_positive_range_skipped_and_crossing_zero_drawn(result):
    # heavy net debt: implied equity at low multiples is below zero
    tgt = make_company("TGT", ebitda_ltm=20.0, total_debt=600.0)
    res = build_comps(_peers(), tgt)
    ev = res.implied["ev_ebitda_ltm"]
    assert ev.low.share_price_local < 0 < ev.high.share_price_local
    fig = football_field(res)
    i = list(fig.data[0].y).index("EV / LTM EBITDA")
    assert fig.data[0].base[i] == 0 and "below zero" in fig.data[0].hovertext[i]
    # now one that is entirely <= 0
    tgt2 = make_company("TGT", ebitda_ltm=5.0, total_debt=5000.0, ebit_ltm=5.0, revenue_ltm=5.0,
                        net_income_ltm=5.0)
    res2 = build_comps(_peers(), tgt2)
    fig2 = football_field(res2)
    assert "ev_ebitda_ltm" in (fig2.layout.meta["skipped"] if fig2 else [])


def test_football_none_without_target_or_ranges():
    assert football_field(build_comps(_peers())) is None
    tgt = make_company("TGT", revenue_ltm=None, ebitda_ltm=None, ebit_ltm=None, net_income_ltm=None,
                       revenue_ntm=None, net_income_ntm=None)
    assert football_field(build_comps(_peers(), tgt)) is None


def _captions(fig, side):
    """Row captions of the football field: {row label: text}. side 'left' = name and weight, 'right' = low - high."""
    x = {"left": 0, "right": 1}[side]
    return {a.y: a.text for a in fig.layout.annotations if a.xref == "paper" and a.x == x}


def _tp(result, weights=None):
    from comps.calc.target_price import target_price
    return target_price(result, weights)


def test_football_with_a_target_price_starts_with_the_blend(result):
    tp = _tp(result)
    fig = football_field(result, tp)
    bar, tick = fig.data
    assert bar.y[0] == charts.BLEND_LABEL == "Peer-implied (blend)"
    assert bar.base[0] == pytest.approx(tp.low) and bar.base[0] + bar.x[0] == pytest.approx(tp.high)
    assert tick.x[0] == pytest.approx(tp.mid)
    assert tp.low < tp.mid < tp.high and tp.mid != pytest.approx(result.target.company.price)
    assert len(bar.y) == len(football_field(result).data[0].y) + 1           # the blend is one extra row
    assert list(bar.y[1:]) != [] and charts.BLEND_LABEL not in bar.y[1:]
    # the blend row is the weighted average of the rows below it
    rows = {line.key: line for line in tp.used}
    assert sum(line.weight * line.mid for line in rows.values()) == pytest.approx(tp.mid)


def test_football_used_rows_carry_their_weight_in_the_label(result):
    tp = _tp(result)
    fig = football_field(result, tp)
    labels = list(fig.data[0].y)[1:]
    for line in tp.used:
        assert f"{line.label} · {line.weight:.0%}" in labels
    assert not any("left out" in label for label in labels)                  # every drawn multiple is in the blend
    custom = football_field(result, _tp(result, {"ev_ebitda_ltm": 3, "pe_ltm": 1}))
    assert "EV / LTM EBITDA · 75%" in custom.data[0].y and "P / E LTM · 25%" in custom.data[0].y


def test_football_left_out_rows_say_so_and_are_grey(result):
    tp = _tp(result, {"ev_ebitda_ltm": 1})
    fig = football_field(result, tp)
    labels = list(fig.data[0].y)
    assert labels[0] == charts.BLEND_LABEL and "EV / LTM EBITDA · 100%" in labels
    left = [label for label in labels if label.endswith(" · left out")]
    assert sorted(left) == sorted(f"{x.label} · left out" for x in tp.left_out
                                  if f"{x.label} · left out" in labels) and len(left) == 5
    colours = dict(zip(labels, fig.data[0].marker.color))
    assert colours["EV / LTM EBITDA · 100%"] == tokens.ACCENT_SOFT          # in the blend: the accent
    assert all(colours[label] != tokens.ACCENT_SOFT for label in left)       # left out: grey
    hover = dict(zip(labels, fig.data[0].hovertext))
    assert "weight set to 0%" in hover[left[0]] and "Weight in the peer-implied price: 100%" in hover["EV / LTM EBITDA · 100%"]


def test_football_row_captions_are_annotations_name_left_and_range_right(result):
    tp = _tp(result)
    fig = football_field(result, tp)
    left, right = _captions(fig, "left"), _captions(fig, "right")
    labels = list(fig.data[0].y)
    assert list(left) == labels == list(right)                                # one pair of captions per row
    assert left[charts.BLEND_LABEL] == f"<b>{charts.BLEND_LABEL}</b>"         # the blend is bold
    assert all(left[label] == label for label in labels[1:])
    assert right[charts.BLEND_LABEL] == f"{tp.low:,.2f} – {tp.high:,.2f}"
    ebitda = next(label for label in labels if label.startswith("EV / LTM EBITDA"))
    iv = result.implied["ev_ebitda_ltm"]
    assert right[ebitda] == f"{iv.low.share_price_local:,.2f} – {iv.high.share_price_local:,.2f}"
    assert not fig.layout.yaxis.showticklabels                               # no axis labels: the captions replace them
    for a in fig.layout.annotations:
        if a.xref == "paper":
            assert a.xanchor == ("left" if a.x == 0 else "right") and a.showarrow is False


def test_football_captions_of_left_out_rows_are_faint(result):
    fig = football_field(result, _tp(result, {"ev_ebitda_ltm": 1}))
    colour = {a.text: a.font.color for a in fig.layout.annotations if a.xref == "paper" and a.x == 0}
    assert colour["EV / LTM EBITDA · 100%"] == tokens.TEXT
    assert colour["P / E LTM · left out"] == tokens.TEXT_FAINT


def test_football_without_a_target_price_still_works(result):
    fig = football_field(result)
    labels = list(fig.data[0].y)
    assert labels and charts.BLEND_LABEL not in labels
    assert labels == [s.label for s in MULTIPLE_SPECS if result.implied[s.key].mid is not None]   # plain names
    assert _captions(fig, "left") == {label: label for label in labels}
    explicit_none = football_field(result, None)
    assert list(explicit_none.data[0].y) == labels


def test_football_with_an_invalid_target_price_has_no_blend_row(result):
    tp = _tp(result, {})                                                      # every weight zero: no valid price
    assert not tp.valid
    fig = football_field(result, tp)
    labels = list(fig.data[0].y)
    assert charts.BLEND_LABEL not in labels and all(label.endswith(" · left out") for label in labels)


# --- cross-cutting -------------------------------------------------------------------------------

def _all_figs(result):
    return [valuation_scatter(result), valuation_scatter(result, "growth"), multiples_strip(result),
            football_field(result)]


def test_transitions_and_revisions(result):
    revs = {"scatter", "strip", "football"}
    for fig in _all_figs(result):
        assert 0 < fig.layout.transition.duration <= 300
        assert fig.layout.uirevision in revs
        assert fig.layout.title.text is None


def test_only_token_colours_are_used(result):
    token_values = {v for k, v in vars(tokens).items() if isinstance(v, str) and k.isupper()}
    token_hex = {v.lower() for v in token_values if v.startswith("#")}
    token_rgb = {tuple(int(v[i:i + 2], 16) for i in (1, 3, 5)) for v in token_hex}
    for fig in _all_figs(result):
        spec = fig.to_plotly_json()
        spec["layout"].pop("template", None)      # plotly's own default template, never applied to our marks
        text = json.dumps(spec, default=str)
        for h in re.findall(r"#[0-9a-fA-F]{6}\b", text):
            assert h.lower() in token_hex, h
        for r, g, b, _ in re.findall(r"rgba\((\d+),(\d+),(\d+),([\d.]+)\)", text):
            assert (int(r), int(g), int(b)) in token_rgb | {(0, 0, 0)}, (r, g, b)


# --- clicked_ticker ------------------------------------------------------------------------------

def test_clicked_ticker_dict_and_attribute_access():
    pt = {"customdata": ["PG", "hover text"], "x": 1}
    assert clicked_ticker({"selection": {"points": [pt]}}) == "PG"
    ev = SimpleNamespace(selection=SimpleNamespace(points=[SimpleNamespace(customdata=("KMB", "x"))]))
    assert clicked_ticker(ev) == "KMB"
    two = {"selection": {"points": [pt, {"customdata": ["CL"]}]}}
    assert clicked_ticker(two) == "PG"


@pytest.mark.parametrize("event", [
    None, {}, {"selection": None}, {"selection": {}}, {"selection": {"points": []}},
    {"selection": {"points": None}}, {"selection": {"points": [{}]}},
    {"selection": {"points": [{"customdata": None}]}}, {"selection": {"points": [{"customdata": []}]}},
    {"selection": {"points": [{"customdata": [""]}]}}, {"selection": {"points": [{"customdata": [5]}]}},
    {"selection": {"points": [{"customdata": "PG"}]}}, {"selection": {"points": 7}}, "junk", 42,
])
def test_clicked_ticker_malformed_returns_none(event):
    assert clicked_ticker(event) is None


def test_rgba_helper_derives_from_token():
    assert charts._rgba(tokens.PEER, 0.5) == "rgba(142,147,155,0.5)"
