"""Interactive Plotly charts for the comps app: valuation scatter, multiples strip, football field.

Pure functions: CompsResult in, plotly Figure out (no Streamlit). Every number comes from the same
objects the tables use (``result.stats``, ``result.implied``, ``Multiple``), and the hover text uses
the formatters of ``comps.ui.view``, so a chart can never disagree with a table.

Colour rules (all from ``comps.ui.tokens``): the accent marks the TARGET only, peers are neutral
grey, amber marks a value that is shown but left out of the statistics. Backgrounds are transparent
so the page shows through; gridlines are faint and only where they help to read a value.

Animation: every figure carries ``transition`` (<= 300 ms) and a fixed ``uirevision``; the scatter
always emits the same three traces in the same order, so Plotly can move points when the peer set
changes instead of redrawing.
"""

from __future__ import annotations

import html
import math
from collections.abc import Mapping
from typing import Any

import plotly.graph_objects as go
from plotly.subplots import make_subplots

from comps.calc.multiples import MULTIPLE_SPECS, SPECS_BY_KEY, CompanyComps, CompsResult, Multiple
from comps.ui import tokens as T
from comps.ui.view import MULT_LABELS, fmt_m, fmt_pct, fmt_price, fmt_x

PLOTLY_CONFIG: dict[str, Any] = {
    "displayModeBar": False,     # no toolbar clutter
    "responsive": True,          # follow the container width (phones)
    "scrollZoom": False,         # a scroll over the chart must scroll the page
    "doubleClick": False,        # no surprise reset / zoom on double click
    "showAxisDragHandles": False,
    "showTips": False,
    "displaylogo": False,
}

_CLEAR = "rgba(0,0,0,0)"
_TICK_FONT = dict(family=T.FONT, size=11, color=T.TEXT_FAINT)


# ----------------------------------------------------------------------------------- small helpers

def _rgba(hex_colour: str, alpha: float) -> str:
    """A token colour with transparency (the only way a tint is derived in this module)."""
    h = hex_colour.lstrip("#")
    r, g, b = (int(h[i:i + 2], 16) for i in (0, 2, 4))
    return f"rgba({r},{g},{b},{alpha})"


def _base_layout(height: int, uirevision: str) -> dict[str, Any]:
    return dict(
        height=height, autosize=True,
        paper_bgcolor=_CLEAR, plot_bgcolor=_CLEAR,
        font=dict(family=T.FONT, size=12, color=T.TEXT_MUTED),
        hoverlabel=dict(bgcolor=T.SURFACE_2, bordercolor=T.BORDER_STRONG, align="left",
                        font=dict(family=T.FONT, size=12, color=T.TEXT)),
        showlegend=False, dragmode=False, hovermode="closest",
        transition={"duration": T.MOTION_MS, "easing": "cubic-out"},
        uirevision=uirevision,
    )


def _hover(name: str, ticker: str, lines: list[str]) -> str:
    """Bold company name, muted ticker, then label/value lines (HTML-escaped)."""
    head = f"<b>{html.escape(name or ticker)}</b>"
    if ticker and ticker != name:
        head += f"  {html.escape(ticker)}"
    return "<br>".join([head] + [html.escape(x) for x in lines])


def _signed_pct(v: float | None) -> str:
    return "n/a" if v is None else f"{v * 100:+.1f}%"


def _company_name(cc: CompanyComps) -> str:
    return cc.company.name or cc.ticker


def _why_left_out(m: Multiple, cap: float | None) -> str:
    """Plain-language reason a value is not in the statistics."""
    if m.outlier:
        return f"Left out of the statistics: above the outlier cap ({cap:.0f}x)" if cap else \
            "Left out of the statistics: above the outlier cap"
    if m.excluded:
        return f"Left out of the statistics: {m.excluded}"
    return ""


def _cap(result: CompsResult, key: str) -> float | None:
    return result.config.outlier_caps.get(SPECS_BY_KEY[key].family)


# ----------------------------------------------------------------------------------- 1. scatter

_X_CHOICES = {
    "margin": "EBITDA margin (LTM)",
    "growth": "Revenue growth (NTM)",
}


def _x_value(cc: CompanyComps, x: str) -> float | None:
    """EBITDA margin = LTM EBITDA / LTM revenue; growth = NTM revenue / LTM revenue - 1.

    Both need a positive LTM revenue; anything missing returns None (company is then not plotted).
    """
    c = cc.company
    rev = c.revenue_ltm
    if rev is None or rev <= 0:
        return None
    if x == "margin":
        return None if c.ebitda_ltm is None else c.ebitda_ltm / rev
    if c.revenue_ntm is None:
        return None
    return c.revenue_ntm / rev - 1


def _padded(lo: float, hi: float, frac: float = 0.12, floor: float = 0.01) -> list[float]:
    span = hi - lo
    pad = max(span * frac, floor)
    return [lo - pad, hi + pad]


def valuation_scatter(result: CompsResult, x: str = "margin") -> go.Figure:
    """EV / LTM EBITDA (y) against EBITDA margin or NTM growth (x); bubble area = market cap.

    Always three traces in this order: peers in the statistics, peers left out, target.
    Companies with NM EV/EBITDA or without the x-value are not drawn; their tickers are listed in
    ``fig.layout.meta["omitted"]``.
    """
    if x not in _X_CHOICES:
        raise ValueError(f"x must be one of {sorted(_X_CHOICES)}, got {x!r}")
    key = "ev_ebitda_ltm"
    cap = _cap(result, key)
    ccy = result.currency

    pts, omitted = [], []
    everyone = [(cc, False) for cc in result.peers] + ([(result.target, True)] if result.target else [])
    for cc, is_target in everyone:
        m = cc.multiples[key]
        xv = _x_value(cc, x)
        if m.is_nm or xv is None:
            omitted.append(cc.ticker)
            continue
        pts.append((cc, m, xv, is_target))

    # y-axis: scale to the values that drive the statistics, the target and the median. A value left
    # out of the statistics that is far above them (e.g. a 120x outlier) is pinned at the top edge
    # instead of squashing everyone else; its true value stays in the hover.
    median = result.stats[key].median
    core = [m.value for cc, m, _, t in pts if m.in_stats or t] + ([median] if median is not None else [])
    y_pool = core or [m.value for _, m, _, _ in pts]
    y_top = max(y_pool) * 1.2 if y_pool else 10.0

    mcaps = [cc.bridge.market_cap for cc, *_ in pts if cc.bridge.market_cap > 0]
    mc_max = max(mcaps) if mcaps else 1.0

    def diameter(mc: float) -> float:
        # Area proportional to market cap -> diameter proportional to its square root, with a floor
        # so small caps stay visible and easy to tap (>= 12 px) and a ceiling so giants do not swamp.
        d = 34.0 * math.sqrt(max(mc, 0.0) / mc_max)
        return max(12.0, min(34.0, d))

    groups: dict[str, list] = {"peer": [], "left": [], "target": []}
    for cc, m, xv, is_target in pts:
        groups["target" if is_target else ("peer" if m.in_stats else "left")].append((cc, m, xv))

    def build(name: str, items: list, marker: dict, target: bool = False) -> go.Scatter:
        xs, ys, sizes, custom = [], [], [], []
        for cc, m, xv in items:
            pinned = m.value > y_top
            ys.append(y_top * 0.96 if pinned else m.value)
            xs.append(xv)
            sizes.append(diameter(cc.bridge.market_cap) + (4 if target else 0))
            c = cc.company
            growth = _x_value(cc, "growth")
            lines = [f"EV / LTM EBITDA: {fmt_x(m.value)}",
                     f"EBITDA margin: {fmt_pct(_x_value(cc, 'margin'))}",
                     f"NTM revenue growth: {fmt_pct(growth)}",
                     f"Market cap: {fmt_m(cc.bridge.market_cap)} {ccy} m"]
            why = _why_left_out(m, cap)
            if why:
                lines.append(why)
            if pinned:
                lines.append("Shown at the top edge of the chart; true value above")
            custom.append([cc.ticker, _hover(_company_name(cc), cc.ticker, lines)])
        return go.Scatter(
            x=xs, y=ys, name=name, mode="markers+text" if target else "markers",
            text=[i[0].ticker for i in items] if target else None,
            textposition="top center", textfont=dict(family=T.FONT, size=12, color=T.ACCENT_TEXT),
            marker=dict(size=sizes, sizemode="diameter", **marker),
            customdata=custom, hovertemplate="%{customdata[1]}<extra></extra>",
            cliponaxis=False, showlegend=bool(items),
            # a click selects a point (the app then leaves that peer out); the others must not fade
            selected=dict(marker=dict(opacity=1)), unselected=dict(marker=dict(opacity=1)),
        )

    fig = go.Figure([
        build("Peers", groups["peer"],
              dict(color=_rgba(T.PEER, 0.75), line=dict(color=T.PEER, width=1))),
        build("Left out of statistics", groups["left"],
              dict(color=_CLEAR, line=dict(color=T.AMBER, width=2))),
        build("Target", groups["target"],
              dict(color=T.ACCENT, line=dict(color=T.ACCENT_TEXT, width=2.5)), target=True),
    ])

    if median is not None:
        # Dashed line at the peer median EV/EBITDA (same number as the statistics table).
        fig.add_hline(y=median, line=dict(color=T.TEXT_FAINT, width=1, dash="dash"), layer="below")
        fig.add_annotation(xref="paper", x=1, xanchor="right", y=median, yanchor="bottom", yshift=2,
                           text=f"Peer median {fmt_x(median)}", showarrow=False,
                           bgcolor=_rgba(T.SURFACE, 0.88), borderpad=2,      # stays readable over a bubble
                           font=dict(family=T.FONT, size=11, color=T.TEXT_MUTED))

    xs_all = [p[2] for p in pts]
    x_range = _padded(min(xs_all), max(xs_all)) if xs_all else [0, 0.3]
    fig.update_layout(
        **_base_layout(420, "scatter"),
        margin=dict(l=8, r=12, t=28, b=8),
        legend=dict(orientation="h", x=0, y=1.02, yanchor="bottom", bgcolor=_CLEAR, borderwidth=0,
                    font=dict(family=T.FONT, size=11, color=T.TEXT_MUTED), itemsizing="constant",
                    itemclick=False, itemdoubleclick=False),
        meta={"omitted": omitted},
    )
    # Three groups (grey / amber hollow / accent) need a key; groups with no points are hidden from it.
    fig.update_layout(showlegend=True)
    fig.update_xaxes(range=x_range, tickformat=".0%", title=dict(text=_X_CHOICES[x], standoff=8),
                     showgrid=False, zeroline=False, showline=True, linecolor=T.AXIS, ticks="outside",
                     tickcolor=T.AXIS, tickfont=_TICK_FONT, nticks=6, automargin=True, fixedrange=True,
                     title_font=dict(family=T.FONT, size=11, color=T.TEXT_MUTED))
    fig.update_yaxes(range=[0, y_top], ticksuffix="x", tickformat=".0f",
                     title=dict(text="EV / LTM EBITDA", standoff=6),
                     showgrid=True, gridcolor=T.GRIDLINE, gridwidth=1, zeroline=False, showline=False,
                     tickfont=_TICK_FONT, nticks=6, automargin=True, fixedrange=True,
                     title_font=dict(family=T.FONT, size=11, color=T.TEXT_MUTED))
    return fig


# ----------------------------------------------------------------------------------- 2. strip

_STRIP_ROW_PX = 64


def multiples_strip(result: CompsResult) -> go.Figure | None:
    """One compact row per multiple: 25th-75th percentile band, median tick, peers, target.

    Skips multiples with no value for any company (NM for all). Each row has its own x-axis starting
    at 0; the upper end is the largest value that drives the statistics (or the target) plus 15%, so
    one outlier cannot flatten the row. A value beyond that is drawn at the edge with a triangle and
    its true value in the hover.
    """
    rows = []
    for spec in MULTIPLE_SPECS:
        companies = [(cc, cc.multiples[spec.key], False) for cc in result.peers]
        if result.target:
            companies.append((result.target, result.target.multiples[spec.key], True))
        companies = [c for c in companies if c[1].value is not None]
        if companies:
            rows.append((spec, companies))
    if not rows:
        return None

    n = len(rows)
    height = _STRIP_ROW_PX * n + 16
    inner = height - 12
    gap_px = 34
    fig = make_subplots(rows=n, cols=1, vertical_spacing=(gap_px / inner) if n > 1 else 0.0)
    stagger = (0.0, 0.17, -0.17)           # tiny vertical offsets so close dots do not hide each other

    for i, (spec, companies) in enumerate(rows, start=1):
        st = result.stats[spec.key]
        cap = _cap(result, spec.key)
        core = [m.value for _, m, t in companies if m.in_stats or t]
        pool = core + ([st.p75] if st.p75 is not None else [])
        hi = max(pool or [m.value for _, m, _ in companies]) * 1.15
        hi = hi if hi > 0 else 1.0

        def hover(cc, m):
            lines = [f"{spec.label}: {fmt_x(m.value)}", f"Peer median: {fmt_x(st.median)}"]
            why = _why_left_out(m, cap)
            if why:
                lines.append(why)
            if m.value > hi:
                lines.append("Shown at the right edge; true value above")
            return [cc.ticker, _hover(_company_name(cc), cc.ticker, lines)]

        def points(sel, y_stagger=True):
            xs, ys, cds, edge = [], [], [], []
            for j, (cc, m, _) in enumerate(sel):
                pinned = m.value > hi
                xs.append(hi * 0.985 if pinned else m.value)
                ys.append(0.5 + (stagger[j % 3] if y_stagger else 0))
                cds.append(hover(cc, m))
                edge.append(pinned)
            return xs, ys, cds, edge

        # 25th-75th percentile band (the "typical range" of the peers in the statistics)
        if st.p25 is not None and st.p75 is not None:
            fig.add_shape(type="rect", x0=st.p25, x1=st.p75, y0=0.12, y1=0.88, row=i, col=1,
                          fillcolor=T.PEER_SOFT, line=dict(width=0), layer="below")

        for name, sel, style in (
            ("Peers", [c for c in companies if not c[2] and c[1].in_stats],
             dict(color=_rgba(T.PEER, 0.85), line=dict(color=T.PEER, width=1))),
            ("Left out", [c for c in companies if not c[2] and not c[1].in_stats],
             dict(color=_CLEAR, line=dict(color=T.AMBER, width=2))),
        ):
            xs, ys, cds, edge = points(sel)
            fig.add_trace(go.Scatter(
                x=xs, y=ys, mode="markers", name=name, customdata=cds,
                marker=dict(size=9, symbol=["triangle-right" if e else "circle" for e in edge], **style),
                hovertemplate="%{customdata[1]}<extra></extra>", cliponaxis=False,
            ), row=i, col=1)

        if st.median is not None:
            fig.add_trace(go.Scatter(
                x=[st.median], y=[0.5], mode="markers", name="Median",
                marker=dict(size=26, symbol="line-ns", color=T.TEXT, line=dict(color=T.TEXT, width=2.5)),
                # empty first element: a click on the median tick is not a company
                customdata=[["", _hover(f"Peer median {fmt_x(st.median)}", "",
                                        [f"25th-75th percentile: {fmt_x(st.p25)} - {fmt_x(st.p75)}"])]],
                hovertemplate="%{customdata[1]}<extra></extra>", cliponaxis=False,
            ), row=i, col=1)

        tgt = [c for c in companies if c[2]]
        xs, ys, cds, edge = points(tgt, y_stagger=False)
        fig.add_trace(go.Scatter(
            x=xs, y=ys, mode="markers+text", name="Target", customdata=cds,
            text=[fmt_x(c[1].value) for c in tgt], textposition="top center",
            textfont=dict(family=T.FONT, size=11, color=T.ACCENT_TEXT),
            marker=dict(size=12, symbol="diamond", color=T.ACCENT, line=dict(color=T.ACCENT_TEXT, width=1.5)),
            hovertemplate="%{customdata[1]}<extra></extra>", cliponaxis=False,
        ), row=i, col=1)

        fig.update_xaxes(range=[0, hi], ticksuffix="x", tickformat=".0f", nticks=5, showgrid=True,
                         gridcolor=T.GRIDLINE, zeroline=False, showline=True, linecolor=T.AXIS,
                         tickfont=_TICK_FONT, fixedrange=True, row=i, col=1)
        fig.update_yaxes(range=[0, 1], visible=False, fixedrange=True, row=i, col=1)
        fig.add_annotation(xref="paper", x=-0.01, xanchor="right", yref=("y domain" if i == 1 else f"y{i} domain"),
                           y=0.5, yanchor="middle", text=MULT_LABELS[spec.key], showarrow=False,
                           font=dict(family=T.FONT, size=11, color=T.TEXT_MUTED))

    fig.update_layout(**_base_layout(height, "strip"), margin=dict(l=104, r=12, t=6, b=6),
                      meta={"keys": [s.key for s, _ in rows]})
    return fig


# ----------------------------------------------------------------------------------- 3. football

def _price_text(v: float, big: bool) -> str:
    return f"{v:,.0f}" if big else f"{v:,.2f}"


BLEND_LABEL = "Peer-implied (blend)"
_FOOTBALL_ROW_PX = 64            # one row: a caption line and the bar under it
_FOOTBALL_CAPTION_SHIFT = 22     # pixels from the centre of the bar up to its caption


def football_field(result: CompsResult, tp=None) -> go.Figure | None:
    """Implied share price range per multiple, in the target's trading currency.

    ``tp`` (a ``comps.calc.target_price.TargetPrice``, optional) adds the blended peer-implied price as
    the first row and shows how each multiple contributes: a multiple in the blend carries its weight
    in the label and the accent colour, one left out of the blend is drawn in grey and says so. The
    blend row is the weighted average of the rows below it, never a separate calculation.

    Bar = implied price at the peers' 25th to 75th percentile multiple; tick = median multiple; the
    dashed line is today's share price. The prices are ``ImpliedValue.share_price_local``, i.e.
    exactly the "Price @ 25th / median / 75th" columns of the implied-valuation table.

    A range entirely at or below zero (implied equity value negative) is not drawn and its key is
    listed in ``fig.layout.meta["skipped"]``. A range that starts below zero is drawn from 0 and the
    hover says so.
    """
    t = result.target
    if t is None:
        return None
    c = t.company
    # Current price in the trading currency - computed exactly like view.implied_frame
    current = c.price / c.fx.rate_price if c.fx and c.fx.rate_price else c.price
    local = c.fx.original_price_currency if c.fx else c.price_currency

    bars, skipped = [], []
    for spec in MULTIPLE_SPECS:
        iv = result.implied.get(spec.key)
        if iv is None or iv.low is None or iv.mid is None or iv.high is None:
            continue
        lo, mid, hi = iv.low.share_price_local, iv.mid.share_price_local, iv.high.share_price_local
        if lo is None or mid is None or hi is None:
            continue
        if hi <= 0:
            skipped.append(spec.key)
            continue
        bars.append((spec, iv, lo, mid, hi))
    if not bars:
        return None

    weights = {line.key: line.weight for line in tp.used} if tp is not None else {}
    why_out = {x.key: x.reason for x in tp.left_out} if tp is not None else {}
    blend = tp is not None and tp.valid

    big = (current or 0) > 1000 or max(b[4] for b in bars) > 1000
    labels, in_blend = [], []
    for spec, *_ in bars:
        if tp is None:
            labels.append(spec.label)
            in_blend.append(True)
        elif spec.key in weights:
            labels.append(f"{spec.label} · {weights[spec.key]:.0%}")
            in_blend.append(True)
        else:
            labels.append(f"{spec.label} · left out")
            in_blend.append(False)
    drawn_lo = [max(b[2], 0.0) for b in bars]
    drawn_mid = [max(b[3], d) for b, d in zip(bars, drawn_lo)]
    highs = [b[4] for b in bars]

    hovers = []
    for spec, iv, lo, mid, hi in bars:
        upside = (mid / current - 1) if current else None
        lines = [f"{spec.label} (peers)",
                 f"Multiple 25th / median / 75th: {fmt_x(iv.low.multiple)} / {fmt_x(iv.mid.multiple)} / "
                 f"{fmt_x(iv.high.multiple)}",
                 f"Price 25th / median / 75th: {fmt_price(lo)} / {fmt_price(mid)} / {fmt_price(hi)} {local}",
                 f"Median vs current {fmt_price(current)}: {_signed_pct(upside)}"]
        if lo < 0:
            lines.append("Low end is below zero (negative implied equity); bar drawn from 0")
        if spec.key in weights:
            lines.append(f"Weight in the peer-implied price: {weights[spec.key]:.0%}")
        elif spec.key in why_out:
            lines.append(f"Left out of the peer-implied price: {why_out[spec.key]}")
        hovers.append(_hover(spec.label, "", lines[1:]))

    if blend:
        # First row: the blended price. It is the weighted average of the rows marked with a weight.
        labels.insert(0, BLEND_LABEL)
        in_blend.insert(0, True)
        drawn_lo.insert(0, tp.low)
        drawn_mid.insert(0, tp.mid)
        highs.insert(0, tp.high)
        hovers.insert(0, _hover("Peer-implied price", "", [
            f"Low / mid / high: {fmt_price(tp.low)} / {fmt_price(tp.mid)} / {fmt_price(tp.high)} {local}",
            f"Mid vs current {fmt_price(current)}: {_signed_pct(tp.upside)}",
            "Weighted average of the multiples below that carry a weight"]))

    fills = [T.ACCENT_SOFT if used else _rgba(T.PEER, 0.14) for used in in_blend]
    edges = [T.ACCENT_LINE if used else _rgba(T.PEER, 0.45) for used in in_blend]
    ticks = [T.TEXT if used else T.TEXT_FAINT for used in in_blend]
    if blend:
        fills[0], edges[0], ticks[0] = _rgba(T.ACCENT, 0.55), T.ACCENT_TEXT, T.INK

    fig = go.Figure()
    fig.add_trace(go.Bar(
        x=[h - l for h, l in zip(highs, drawn_lo)], base=drawn_lo, y=labels, orientation="h",
        marker=dict(color=fills, line=dict(color=edges, width=1)),
        hovertext=hovers, hovertemplate="%{hovertext}<extra></extra>", name="Range (25th-75th)",
        width=0.36,
    ))
    fig.add_trace(go.Scatter(
        x=drawn_mid, y=labels, mode="markers", name="Median",
        marker=dict(symbol="line-ns", size=24, color=ticks, line=dict(color=ticks, width=2.5)),
        hovertext=hovers, hovertemplate="%{hovertext}<extra></extra>", cliponaxis=False,
    ))
    # x-range: every bar and the current-price line, with a little air on both sides
    xs = drawn_lo + highs + ([current] if current else [])
    lo_x, hi_x = min(xs), max(xs)
    span = (hi_x - lo_x) or abs(hi_x) * 0.2 or 1.0
    pad = span * 0.06
    x_range = [lo_x - pad, hi_x + pad]

    if current:
        fig.add_shape(type="line", xref="x", yref="paper", x0=current, x1=current, y0=0, y1=1,
                      line=dict(color=T.TEXT, width=1, dash="dash"))
        right_half = (current - x_range[0]) / (x_range[1] - x_range[0]) > 0.6
        fig.add_annotation(xref="x", x=current, yref="paper", y=1, yanchor="bottom", yshift=4,
                           xanchor="right" if right_half else "left", showarrow=False,
                           text=f"Current {fmt_price(current)} {local}",
                           font=dict(family=T.FONT, size=11, color=T.TEXT))

    # Row captions sit ABOVE each bar (name and weight on the left, low - high on the right) instead of
    # in a left margin, so the bars keep the full width of the card on a 375px phone as well.
    for i, label in enumerate(labels):
        strong = blend and i == 0
        colour = T.TEXT if (strong or in_blend[i]) else T.TEXT_FAINT
        name = f"<b>{label}</b>" if strong else label
        fig.add_annotation(xref="paper", x=0, xanchor="left", yref="y", y=label, yshift=_FOOTBALL_CAPTION_SHIFT,
                           showarrow=False, text=name, bgcolor=T.SURFACE, borderpad=1,
                           font=dict(family=T.FONT, size=12, color=colour))
        fig.add_annotation(xref="paper", x=1, xanchor="right", yref="y", y=label, yshift=_FOOTBALL_CAPTION_SHIFT,
                           showarrow=False,
                           text=f"{_price_text(drawn_lo[i], big)} – {_price_text(highs[i], big)}",
                           bgcolor=T.SURFACE, borderpad=1,
                           font=dict(family=T.FONT, size=12, color=T.TEXT_MUTED if in_blend[i] else T.TEXT_FAINT))

    height = _FOOTBALL_ROW_PX * len(labels) + 76
    fig.update_layout(**_base_layout(height, "football"), margin=dict(l=4, r=4, t=30, b=8),
                      meta={"skipped": skipped})
    fig.update_xaxes(range=x_range, tickformat=",.0f" if big else ",.2~f", nticks=5,
                     title=dict(text=f"Implied share price ({local})", standoff=6),
                     title_font=dict(family=T.FONT, size=11, color=T.TEXT_MUTED),
                     showgrid=True, gridcolor=T.GRIDLINE, zeroline=False, showline=False,
                     tickfont=_TICK_FONT, fixedrange=True, automargin=True)
    fig.update_yaxes(categoryorder="array", categoryarray=labels, autorange="reversed",
                     showgrid=False, zeroline=False, showline=False, ticks="", showticklabels=False,
                     fixedrange=True)
    return fig


# ----------------------------------------------------------------------------------- 4. clicks

def _get(obj: Any, name: str) -> Any:
    """Attribute or key access, never raising (Streamlit returns dict-like objects)."""
    if obj is None:
        return None
    try:
        if isinstance(obj, Mapping):
            return obj.get(name)
        return getattr(obj, name, None)
    except Exception:
        return None


def clicked_ticker(event: Any) -> str | None:
    """Ticker of the first selected point of a ``st.plotly_chart(on_select=...)`` event, else None."""
    try:
        points = _get(_get(event, "selection"), "points")
        if not points or isinstance(points, (str, bytes)):
            return None
        first = points[0]
        custom = _get(first, "customdata")
        if custom is None or isinstance(custom, (str, bytes)) or not len(custom):
            return None
        ticker = custom[0]
        return ticker if isinstance(ticker, str) and ticker else None
    except Exception:
        return None
