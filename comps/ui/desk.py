"""Recorded Ferrari inputs and dated workbook fallback. Neither path calls a provider."""
from datetime import date, datetime
from functools import lru_cache
from html import escape
from io import BytesIO
import json
from pathlib import Path

import pandas as pd
from openpyxl import load_workbook

from comps.calc.multiples import MULTIPLE_SPECS, build_comps
from comps.calc.target_price import target_price
from comps.recorded import decode_company
from comps.output.excel import workbook_bytes
from comps.peers.alternatives import PeerSetOption
from comps.ui import charts, tokens

DEMO = Path(__file__).resolve().parents[2] / "assets" / "ferrari.json"


@lru_cache(maxsize=2)
def ferrari(mode):
    data = json.loads(DEMO.read_text())
    names = tuple(data["sets"][mode])
    companies = data["companies"]
    result = build_comps([decode_company(companies[t]) for t in names], decode_company(companies["RACE.MI"]))
    label, rule = (
        ("Auto-selected", "Ranked by business description, industry, margins, size and growth.")
        if mode == "auto" else
        ("Curated luxury", "Luxury houses and Porsche test the value of scarcity and pricing power.")
    )
    option = PeerSetOption(mode, label, rule, names, pd.DataFrame())
    return result, option, target_price(result)


@lru_cache(maxsize=2)
def demo_book(mode):
    result, option, _ = ferrari(mode)
    return workbook_bytes(result, peer_set=option)


def field(mode):
    result, _, tp = ferrari(mode)
    fig = charts.football_field(result, tp)
    # Both samples use the same price and axis, including the widest individual multiple.
    ceiling = max(iv.high.share_price_local for key in ("auto", "curated")
                  for iv in ferrari(key)[0].implied.values() if iv.high)
    fig.update_xaxes(range=[0, max(ceiling, tp.current) * 1.06], title=None, tickprefix="€")
    fig.update_layout(height=348, margin_l=0, paper_bgcolor=tokens.BG, plot_bgcolor=tokens.BG)
    # Each included multiple has equal weight. Avoid six rounded 17% labels totalling 102%.
    fig.data[0].marker.color = [tokens.ACCENT] + [tokens.PEER_SOFT] * (len(fig.data[0].x) - 1)
    fig.data[0].marker.line.color = [tokens.ACCENT] + [tokens.TEXT_FAINT] * (len(fig.data[0].x) - 1)
    # The comparison underneath the chart replaces the floating tooltip.
    fig.update_layout(hovermode=False, transition_duration=0)
    fig.layout.shapes[0].line.update(color=tokens.ACCENT_TEXT, width=2)
    for note in fig.layout.annotations:
        note.bgcolor = tokens.BG
        if note.text.endswith("%"):
            note.text = note.text.rsplit(" · ", 1)[0]
        if note.text.startswith("Current"):
            note.text = f"Market €{tp.current:.2f}"
            note.font.color = tokens.ACCENT_TEXT
    return fig


def price_scale():
    """Fixed demo scale. Both sets share the same recorded market price."""
    auto, luxury = (ferrari(k)[2] for k in ("auto", "curated"))
    ceiling = max(auto.high, luxury.high, auto.current)
    props = []
    for key, tp in (("auto", auto), ("lux", luxury)):
        props.extend((f"--{key}-start:{100 * tp.low / ceiling:.4f}%",
                      f"--{key}-span:{(tp.high - tp.low) / ceiling:.6f}",
                      f"--{key}-mid:{100 * tp.mid / ceiling:.4f}%"))
    ticks = "".join("<i></i>" for _ in range(41))
    return (f'<div class="price-scale" style="{";".join(props)}">'
            f'<div class="graduations" aria-hidden="true">{ticks}</div>'
            '<div class="band"></div><div class="needle"></div>'
            f'<div class="alternative"><span>Auto €{auto.mid:.2f}</span>'
            f'<span>Luxury €{luxury.mid:.2f}</span></div>'
            f'<div class="scale-market" style="left:{100 * auto.current / ceiling:.4f}%">'
            f'<span>Market €{auto.current:.2f}</span></div><span>€0</span></div>')


def comparison(mode):
    """Both local-currency prices, indexed in the order of the field's visible rows."""
    auto, luxury = (ferrari(key)[2] for key in ("auto", "curated"))
    rows = [("Blend", auto.mid, luxury.mid)]
    for spec in MULTIPLE_SPECS:
        key = spec.key
        values = [ferrari(k)[0].implied[key] for k in ("auto", "curated")]
        if all(v.mid and v.high.share_price_local > 0 for v in values):
            rows.append((spec.label, *(v.mid.share_price_local for v in values)))
    options = "".join(f'<option value="{i}">{escape(label)}</option>'
                      for i, (label, _, _) in enumerate(rows))
    return (f'<div class="compare {mode}"><select aria-label="Compare implied prices by multiple">{options}</select>'
            + "".join(f'<div class="pair"><span>Auto <b>€{left:.2f}</b></span>'
                      f'<span>Luxury <b>€{right:.2f}</b></span>'
                      f'<span>Luxury − auto <b>{'+' if right >= left else '−'}€{abs(right-left):.2f}</b></span></div>' for _, left, right in rows)
            + '</div>')


@lru_cache(maxsize=16)
def snapshot_date(ticker: str, payload: bytes) -> date | None:
    """The manifest dates the job. Verify the workbook identity and read its market date."""
    try:
        book = load_workbook(BytesIO(payload), read_only=True)
        try:
            if not {"Company Data", "Comps", "Implied Valuation", "Notes"} <= set(book.sheetnames):
                return None
            sheet = book["Comps"]
            if not str(sheet["A1"].value).endswith(f"({ticker})"):
                return None
            return datetime.strptime(sheet["A3"].value, "Market data as of %d-%b-%Y").date()
        finally:
            book.close()
    except Exception:
        return None
