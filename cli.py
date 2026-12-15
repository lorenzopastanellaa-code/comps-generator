"""Command-line interface: ticker -> peers -> comps preview -> Excel.

    python cli.py RACE.MI
    python cli.py ferrari                         # a company name works too; several matches are listed
    python cli.py RACE.MI --peers 8 --region Europe --band 0.2 5 --currency EUR
    python cli.py RACE.MI --include RMS.PA MC.PA --exclude STLAM.MI
    python cli.py NESN.SW --peers-only            # the ranked candidates and the peer sets available
    python cli.py RACE.MI --peer-set industry     # same industry, closest size (see --peers-only)
    python cli.py RACE.MI --weights ev_ebitda_ltm=40,pe_ntm=40,ev_revenue_ltm=20   # target price weights

Same engine as the Streamlit app (comps.pipeline); the Excel file is identical.
"""

from __future__ import annotations

import argparse
import inspect
import json
import sys
from pathlib import Path

import pandas as pd

from comps.calc.multiples import MULTIPLE_SPECS, CompsConfig
from comps.calc.target_price import WeightsError, parse_weights, target_price
from comps.data.fetch import DataFetchError
from comps.data.fx import FxError
from comps.output.excel import export_comps
from comps.peers.search import format_matches
from comps.peers.select import PeerSelectionError, format_selection, select_peers
from comps.peers.universe import REGION_CHOICES
from comps.pipeline import (
    PEER_SETS,
    Services,
    build_from_tickers,
    choose_peer_set,
    default_services,
    peer_config_for,
    resolve_curated,
)
from comps.reference import curated_peers_for
from comps.ui.view import (
    comparability_text,
    cross_check_text,
    ev_bridge_frame,
    flags_list,
    hidden_note,
    implied_frame,
    multiples_frame,
    option_frame,
    other_sets_lines,
    screen_fit_text,
    set_label,
    sets_text,
    summary_dict,
    table_footnotes,
    target_price_text,
)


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
                   help="default/auto = the automatic screen; industry = same industry, closest size; "
                        "profile = similar margins and growth (alternatives are not offered for every "
                        "company: --peers-only lists them); curated = the hand-picked set from "
                        "peers_overrides.yaml (error if the ticker has none)")
    p.add_argument("--exclude-leases", action="store_true", help="leave lease liabilities out of debt")
    p.add_argument("--refresh", action="store_true", help="ignore the 24h cache and re-download")
    p.add_argument("--peers-only", action="store_true", help="show the ranked candidates and the peer sets available, then stop")
    p.add_argument("--no-excel", action="store_true", help="print the comps but don't write the Excel file")
    p.add_argument("--weights", default=None, metavar="MULTIPLE=WEIGHT,...",
                   help="weights for the peer-implied target price, e.g. "
                        "ev_ebitda_ltm=40,pe_ntm=40,ev_revenue_ltm=20 (multiples not named get zero; weights are "
                        "rescaled to 100%% over the multiples that give a valid price; default: equal weights). "
                        "Keys: " + ", ".join(s.key for s in MULTIPLE_SPECS))
    p.add_argument("--out", default=None, help="Excel path (default ./output/<TICKER>_comps_<date>.xlsx)")
    p.add_argument("--summary-json", default=None, metavar="PATH",
                   help="also write the headline numbers (peer median EV/EBITDA, peer-implied price) as JSON; "
                        "used by the daily refresh for the app's landing-page preview")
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
    # Checked before any market data is fetched, so a typo costs nothing.
    try:
        weights = parse_weights(args.weights)
    except WeightsError as exc:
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
        # The alternatives re-rank the candidates just screened (no extra market-data calls). One that is not
        # available for this company is a clean error naming the ones that are.
        option, alternatives = choose_peer_set(sel, args.peer_set, args.peers)
    except (PeerSelectionError, DataFetchError, FxError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print(format_selection(sel, args.peers))
    print(f"\nPEER SET USED: {set_label(option, sel)}. {option.how}")
    if option.key != "auto":
        _print_table(f"{set_label(option)}: the peers ({option.value_label})", option_frame(option))
    if args.peers_only:
        cur = curated_peers_for(ticker)
        auto, _ = choose_peer_set(sel, "auto", args.peers, alternatives)
        print("\n" + sets_text(sel, auto, alternatives, cur.label if cur else None))
        print("\n" + screen_fit_text(sel, option.tickers))
        return 0

    peer_tickers = list(option.tickers)
    if not peer_tickers:
        print("error: no peers passed the filters: widen --band or --region, or use --include", file=sys.stderr)
        return 1
    try:
        run = build_from_tickers(ticker, peer_tickers, args.currency.upper(),
                                 CompsConfig(include_leases=not args.exclude_leases),
                                 services.provider, services.fx_provider, args.refresh,
                                 peer_set=option, alternatives=alternatives)
    except (DataFetchError, FxError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    run.selection = sel
    res = run.result

    _print_table(f"EV BUILD-UP ({res.currency} millions)", ev_bridge_frame(res))
    _print_table("TRADING MULTIPLES  (* above outlier cap, † captive finance or holding structure, "
                 "§ NTM consensus on a different basis; all excluded from the statistics)",
                 multiples_frame(res))
    _, footnotes = table_footnotes(res)
    for line in footnotes:
        print(f"  {line}")
    # Multiples that are NM for every company are not in the tables; say so once (here, not twice).
    note = hidden_note(res)
    if note:
        print(f"  {note}")
    _print_table("IMPLIED VALUATION OF THE TARGET", implied_frame(res))
    # The headline: the price the target would have on its peers' multiples, blended with the weights.
    tp = target_price(res, weights)
    print("\n" + target_price_text(tp, run.comparability))
    cross = cross_check_text(res)
    if cross:
        print("  " + cross)
    # One verdict on whether the peers fit the target (it includes the implied-price check of D-046).
    print("\n" + comparability_text(run.comparability, other_sets_lines(run)))
    notes = flags_list(res, run.failures)
    if notes:
        print("\nNOTES")
        for n in notes:
            print(f"  - {n}")

    if not args.no_excel:
        options = run.export_options()
        # export_comps gained a `weights` keyword (the Excel shows the same target price); pass it only
        # when the installed version has it, so the CLI also works against an older export module.
        if "weights" in inspect.signature(export_comps).parameters:
            options["weights"] = weights
        path = export_comps(res, args.out, sel, run.failures, **options)
        print(f"\nSaved {path}")
    if args.summary_json:
        # Headline numbers of this run, for the app's landing-page preview (written by the daily refresh).
        summary = summary_dict(res, tp, res.target.company.data_date.isoformat(), run.comparability)
        if not args.no_excel and args.peer_set in ("auto", "default") and not args.include:
            from comps.recorded import encode
            summary["recording"] = encode(run, Path(path).read_bytes())
        Path(args.summary_json).write_text(json.dumps(summary, indent=2, default=str) + "\n")
        print(f"Saved {args.summary_json}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
