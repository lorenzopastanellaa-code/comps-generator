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
from comps.data.models import CompanyData, FxInfo
from comps.output.excel import workbook_bytes
from comps.peers.alternatives import PeerSetOption
from comps.ui import charts, tokens

DEMO = Path(__file__).resolve().parents[2] / "assets" / "ferrari.json"


def _company(record):
    d = dict(record)
    for k in ("balance_sheet_date", "ltm_period_end", "last_fiscal_year_end", "data_date"):
        d[k] = date.fromisoformat(d[k]) if d[k] else None
    d["fetched_at"] = datetime.fromisoformat(d["fetched_at"])
    d["warnings"] = tuple(d["warnings"])
    fx = d.pop("fx")
    fx["fx_date"] = date.fromisoformat(fx["fx_date"])
    fx["rate_dates"] = tuple(map(date.fromisoformat, fx["rate_dates"]))
    return CompanyData(**d, fx=FxInfo(**fx))


@lru_cache(maxsize=2)
def ferrari(mode):
    data = json.loads(DEMO.read_text())
    names = tuple(data["sets"][mode])
    companies = data["companies"]
    result = build_comps([_company(companies[t]) for t in names], _company(companies["RACE.MI"]))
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
    # The comparison underneath the chart replaces the floating tooltip.
    fig.update_layout(hovermode=False, transition_duration=0)
    fig.layout.shapes[0].line.update(color=tokens.ACCENT_TEXT, width=2)
    for note in fig.layout.annotations:
        note.bgcolor = tokens.BG
        if note.text.startswith("Current"):
            note.text = f"Market €{tp.current:.2f}"
            note.font.color = tokens.ACCENT_TEXT
    return fig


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
                      f'<span>Luxury <b>€{right:.2f}</b></span></div>' for _, left, right in rows)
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
