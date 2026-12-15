"""Rebuild from the exact daily inputs without mixing in a fresh quote."""
import json

import cli
import pytest

from comps import refresh
from comps.calc.multiples import CompsConfig
from comps.calc.target_price import target_price
from comps.pipeline import Services
from tests.test_cli import VariedStub, DATA, StubFx, make_universe


def make_recording(root):
    folder = root / "latest"
    folder.mkdir()
    path = folder / "TGT_comps.xlsx"
    svc = Services(VariedStub(DATA), StubFx(), make_universe(), None)
    assert cli.main(["TGT", "--peers", "4", "--out", str(path),
                     "--summary-json", str(path.with_suffix(".json"))], services=svc) == 0
    (folder / "manifest.json").write_text(json.dumps({
        "refreshed_at": "2026-12-11T21:00:00+00:00", "peers": 4, "currency": "USD",
        "tickers": {"TGT": {"file": path.name, "status": "ok"}}}))
    return path


def test_rebuild_edited_snapshot(tmp_path):
    path = make_recording(tmp_path)
    summary = refresh.load_summary("TGT", tmp_path)
    assert "recording" in summary
    from comps.recorded import load
    rec = load("TGT", tmp_path)
    peers = rec.selection.peer_tickers
    assert "PART2" not in peers
    assert target_price(rec.build(peers, CompsConfig())).mid == pytest.approx(summary["target_price"]["mid"])
    result = rec.build(peers[1:], CompsConfig(include_leases=False))
    assert [p.ticker for p in result.peers] == peers[1:]
    assert not result.config.include_leases
    with pytest.raises(ValueError):
        rec.build(["UNKNOWN"], CompsConfig())
    assert load("../TGT", tmp_path) is None
    path.write_bytes(b"changed")
    assert load("TGT", tmp_path) is None
