"""Command-line interface: ticker -> peers -> comps preview -> Excel.

    python cli.py RACE.MI
    python cli.py ferrari                         # a company name works too; several matches are listed
    python cli.py RACE.MI --peers 8 --region Europe --band 0.2 5 --currency EUR
    python cli.py RACE.MI --include RMS.PA MC.PA --exclude STLAM.MI
    python cli.py NESN.SW --peers-only            # just show the ranked candidates

Same engine as the Streamlit app (comps.pipeline); the Excel file is identical.
"""

from __future__ import annotations

import argparse
import sys

import pandas as pd

from comps.calc.multiples import CompsConfig
from comps.data.fetch import DataFetchError
from comps.data.fx import FxError
from comps.output.excel import export_comps
from comps.peers.search import format_matches
from comps.peers.select import PeerSelectionError, format_selection, select_peers
from comps.peers.universe import REGION_CHOICES
from comps.pipeline import PEER_SETS, Services, build_from_tickers, default_services, peer_config_for, resolve_curated
from comps.ui.view import ev_bridge_frame, flags_list, implied_frame, multiples_frame, table_footnotes


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="python cli.py",
        description="Global trading comps: find peers, compute multiples, export a bank-style Excel.",
    )
    p.add_argument("ticker", nargs="+", metavar="COMPANY",
                   help="Yahoo ticker (AAPL, RACE.MI, NESN.SW, 7203.T) or company name (ferrari, louis vuitton). "
                        "If the name could mean several companies they are listed and nothing is run "
                        "(exit code 3)")
    p.add_argument("--peers", type=int, default=10, help="number of peers in the comps (default 10)")
    p.add_argument("--region", default="Global", choices=REGION_CHOICES, help="peer region (default Global)")
    p.add_argument("--band", type=float, nargs=2, default=(0.1, 10.0), metavar=("LOW", "HIGH"),
                   help="market-cap size band vs target (default 0.1 10)")
    p.add_argument("--currency", default="USD", help="reporting currency (default USD)")
    p.add_argument("--include", nargs="*", default=[], metavar="TICKER", help="peers to add manually")
    p.add_argument("--exclude", nargs="*", default=[], metavar="TICKER", help="peers to remove")
    p.add_argument("--peer-set", default="default", choices=PEER_SETS,
                   help="default/auto = the automatic screen; curated = the hand-picked set from "
                        "peers_overrides.yaml (error if the ticker has none)")
    p.add_argument("--exclude-leases", action="store_true", help="leave lease liabilities out of debt")
    p.add_argument("--refresh", action="store_true", help="ignore the 24h cache and re-download")
    p.add_argument("--peers-only", action="store_true", help="show the ranked candidates and stop")
    p.add_argument("--no-excel", action="store_true", help="print the comps but don't write the Excel file")
    p.add_argument("--out", default=None, help="Excel path (default ./output/<TICKER>_comps_<date>.xlsx)")
    return p


def _print_table(title: str, df: pd.DataFrame) -> None:
    print(f"\n{title}")
    with pd.option_context("display.max_columns", None, "display.width", 250, "display.max_colwidth", 30):
        print(df.to_string())


def main(argv: list[str] | None = None, services: Services | None = None) -> int:
    args = build_parser().parse_args(argv)
    query = " ".join(args.ticker).strip()
    if args.peers < 1:
        print("error: --peers must be at least 1", file=sys.stderr)
        return 2
    try:
        cfg = peer_config_for(args.peers, tuple(args.band), args.region)
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    services = services or default_services()

    # Name or ticker -> ticker (same lookup as the app, D-056). Never a silent guess.
    res = services.name_index.resolve(query)
    if res.status == "none":
        print(f"error: {res.reason}", file=sys.stderr)
        return 1
    if res.status == "ambiguous":
        print(f"{res.reason} Run again with one of these tickers:")
        print(format_matches(res.matches))
        return 3
    ticker = res.ticker
    if res.match is not None and query.upper() != ticker:
        print(f"'{query}' -> {res.match.label}")

    try:
        curated = resolve_curated(ticker, args.peer_set)
        sel = select_peers(ticker, cfg, include=[t.upper() for t in args.include],
                           exclude=[t.upper() for t in args.exclude], universe=services.universe,
                           provider=services.provider, fx_provider=services.fx_provider, curated=curated,
                           descriptions=services.descriptions)
    except (PeerSelectionError, DataFetchError, FxError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print(format_selection(sel, args.peers))
    if args.peers_only:
        return 0

    peer_tickers = list(sel.top(args.peers).index)
    if not peer_tickers:
        print("error: no peers passed the filters: widen --band or --region, or use --include", file=sys.stderr)
        return 1
    try:
        run = build_from_tickers(ticker, peer_tickers, args.currency.upper(),
                                 CompsConfig(include_leases=not args.exclude_leases),
                                 services.provider, services.fx_provider, args.refresh)
    except (DataFetchError, FxError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    run.selection = sel
    res = run.result

    _print_table(f"EV BUILD-UP ({res.currency} millions)", ev_bridge_frame(res))
    _print_table("TRADING MULTIPLES  (* = above outlier cap, † = captive finance; both excluded from statistics)",
                 multiples_frame(res))
    _, footnotes = table_footnotes(res)
    for line in footnotes:
        print(f"  {line}")
    _print_table("IMPLIED VALUATION OF THE TARGET", implied_frame(res))
    if res.sanity.triggered:
        print(f"\nWARNING: {res.sanity.message()}")
    notes = flags_list(res, run.failures)
    if notes:
        print("\nNOTES")
        for n in notes:
            print(f"  - {n}")

    if not args.no_excel:
        path = export_comps(res, args.out, sel, run.failures)
        print(f"\nSaved {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
