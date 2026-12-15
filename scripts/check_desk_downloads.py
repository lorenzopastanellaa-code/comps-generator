"""After desk_browser.py, recalculate the browser downloads against the fixture pipeline."""
from pathlib import Path

from comps.pipeline import run_comps
from comps.ui.desk import ferrari
from tests.desk_app import services
from tests.test_desk import reconcile

folder = Path("output/desk-check")
reconcile(ferrari("curated")[0], folder / "luxury.xlsx")
print("Curated Ferrari workbook matches", flush=True)
svc = services()
for symbol in ("AAPL", "RACE.MI", "NESN.SW"):
    result = run_comps(symbol, provider=svc.provider, fx_provider=svc.fx_provider,
                       universe=svc.universe, descriptions=None).result
    reconcile(result, folder / f"{symbol}.xlsx")
    print(symbol, "matches", flush=True)
