"""Dated inputs for a repeatable valuation when Yahoo refuses a hosted session."""
from dataclasses import asdict, dataclass
from datetime import date, datetime
from hashlib import sha256
import json

import pandas as pd

from comps import refresh
from comps.calc.multiples import build_comps
from comps.data.models import CompanyData, FxInfo, ScreeningData
from comps.peers.select import PeerConfig, PeerSelection, ScoreWeights, TargetProfile


def decode_company(record):
    d = dict(record)
    for k in ("balance_sheet_date", "ltm_period_end", "last_fiscal_year_end", "data_date"):
        d[k] = date.fromisoformat(d[k]) if d[k] else None
    d["fetched_at"] = datetime.fromisoformat(d["fetched_at"])
    d["warnings"] = tuple(d["warnings"])
    fx = d.pop("fx")
    fx["fx_date"] = date.fromisoformat(fx["fx_date"])
    fx["rate_dates"] = tuple(map(date.fromisoformat, fx["rate_dates"]))
    return CompanyData(**d, fx=FxInfo(**fx))


def encode(run, workbook):
    """Only keep the successful companies, never provider sessions or raw responses."""
    sel = run.selection
    peers = [p.ticker for p in run.result.peers]
    return {
        "version": 1, "sha256": sha256(workbook).hexdigest(),
        "target": asdict(sel.target), "config": asdict(sel.config),
        "as_of": sel.as_of.isoformat(), "band_usd": sel.band_usd,
        "size_floor_applied": sel.size_floor_applied, "uses_descriptions": sel.uses_descriptions,
        "funnel": sel.funnel, "warnings": sel.warnings, "related": sel.related,
        "candidates": json.loads(sel.candidates.loc[peers].to_json(orient="index", double_precision=15)),
        "companies": [asdict(c.company) for c in [run.result.target, *run.result.peers]],
    }


@dataclass
class Recording:
    selection: PeerSelection
    target: CompanyData
    peers: dict[str, CompanyData]

    def build(self, chosen, config):
        if not chosen or len(set(chosen)) != len(chosen) or not set(chosen) <= self.peers.keys():
            raise ValueError("Choose peers from the recorded screen.")
        return build_comps([self.peers[t] for t in chosen], self.target, config)


def load(ticker, folder):
    """A missing, legacy, malformed or mismatched pair cannot power an interactive build."""
    try:
        info = (refresh.load_latest(folder) or {}).get("tickers", {}).get(ticker)
        if not info or not info["path"] or info["file"] != refresh.file_name(ticker):
            return None
        summary = refresh.load_summary(ticker, folder)
        if not summary or summary["ticker"] != ticker or "recording" not in summary:
            return None
        data = summary["recording"]
        if data["version"] != 1 or sha256(info["path"].read_bytes()).hexdigest() != data["sha256"]:
            return None
        target, *others = map(decode_company, data["companies"])
        peers = {p.ticker: p for p in others}
        if (target.ticker != ticker or data["target"]["ticker"] != ticker or not peers
                or ticker in peers or len(peers) != len(others)
                or list(peers) != list(data["candidates"])
                or target.data_date.isoformat() != summary["as_of"]
                or any(c.fx.fx_date != target.fx.fx_date or c.fx.reporting_currency != summary["currency"]
                       for c in [target, *others])):
            return None
        profile = dict(data["target"])
        profile["screening"] = ScreeningData(**profile["screening"])
        cfg = dict(data["config"])
        cfg["weights"] = ScoreWeights(**cfg["weights"])
        cfg["size_band"] = tuple(cfg["size_band"])
        frame = pd.DataFrame.from_dict(data["candidates"], orient="index")
        frame.index.name = "ticker"
        selection = PeerSelection(
            TargetProfile(**profile), frame, data["funnel"] + [
                {"step": "Stale snapshot", "count": len(peers),
                 "detail": "Recorded Yahoo Finance inputs with complete company records for this build."}],
            PeerConfig(**cfg),
            date.fromisoformat(data["as_of"]), recorded=True, warnings=data["warnings"], related=data["related"],
            band_usd=tuple(data["band_usd"]), size_floor_applied=data["size_floor_applied"],
            uses_descriptions=data["uses_descriptions"])
        return Recording(selection, target, peers)
    except (OSError, KeyError, TypeError, ValueError, AttributeError):
        return None
