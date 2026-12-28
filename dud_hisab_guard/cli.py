# SPDX-License-Identifier: MIT
"""Command line interface: `dud-hisab-guard audit|rate`."""
from __future__ import annotations

import argparse
import sys
from datetime import date
from decimal import Decimal
from pathlib import Path

from .core import RateChart, audit, dec, read_csv_text
from .report import render_findings_csv, render_json, render_text


def _chart(args: argparse.Namespace) -> RateChart:
    return RateChart(
        base_fat=Decimal(args.base_fat), base_rate=Decimal(args.base_rate),
        step_per_tenth=Decimal(args.step_per_tenth), min_fat=Decimal(args.min_fat),
        min_snf=Decimal(args.min_snf), max_fat=Decimal(args.max_fat),
        max_litres_per_shift=Decimal(args.max_litres),
    )


def _add_chart_flags(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--base-fat", default="4.0", help="fat %% the base rate applies to")
    parser.add_argument("--base-rate", default="50", help="Tk per litre at base fat (your chart, never guessed)")
    parser.add_argument("--step-per-tenth", default="1.10", help="Tk change per 0.1%% fat")
    parser.add_argument("--min-fat", default="3.5")
    parser.add_argument("--min-snf", default="8.0")
    parser.add_argument("--max-fat", default="6.5")
    parser.add_argument("--max-litres", default="100", help="sanity cap per farmer per shift")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="dud-hisab-guard",
                                     description="Offline milk-collection hisab audit for Bangladesh.")
    sub = parser.add_subparsers(dest="command", required=True)

    rate = sub.add_parser("rate", help="price one fat reading on your rate chart")
    rate.add_argument("--fat", required=True)
    rate.add_argument("--litres", default="1")
    _add_chart_flags(rate)

    aud = sub.add_parser("audit", help="audit farmers/collections/payments CSV registers")
    aud.add_argument("--farmers", required=True)
    aud.add_argument("--collections", required=True)
    aud.add_argument("--payments", required=True)
    aud.add_argument("--dispatches", help="optional plant dispatch CSV")
    aud.add_argument("--as-of", help="YYYY-MM-DD (default: latest register date)")
    aud.add_argument("--tolerance", default="1.00", help="Tk rounding tolerance")
    aud.add_argument("--stale-days", type=int, default=10)
    aud.add_argument("--dormant-days", type=int, default=7)
    aud.add_argument("--format", choices=("text", "json", "csv"), default="text")
    aud.add_argument("--no-drafts", action="store_true", help="omit EN/BN statement drafts (text format)")
    aud.add_argument("--strict", action="store_true",
                     help="exit 2 when any critical/high finding exists")
    _add_chart_flags(aud)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    chart = _chart(args)
    if args.command == "rate":
        fat = dec(args.fat)
        litres = dec(args.litres)
        if fat is None or litres is None or litres <= 0:
            print("error: --fat and a positive --litres are required", file=sys.stderr)
            return 1
        rate = chart.rate_for(fat)
        print(f"fat {fat}% -> Tk {rate}/L; {litres} L = Tk {(rate * litres).quantize(Decimal('0.01'))}")
        return 0

    def load(path: str) -> list[dict]:
        return read_csv_text(Path(path).read_text(encoding="utf-8-sig"))

    try:
        result = audit(
            load(args.farmers), load(args.collections), load(args.payments),
            dispatches=load(args.dispatches) if args.dispatches else None,
            chart=chart,
            as_of=date.fromisoformat(args.as_of) if args.as_of else None,
            tolerance=Decimal(args.tolerance), stale_days=args.stale_days,
            dormant_days=args.dormant_days,
        )
    except (OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    if args.format == "json":
        sys.stdout.write(render_json(result))
    elif args.format == "csv":
        sys.stdout.write(render_findings_csv(result))
    else:
        sys.stdout.write(render_text(result, include_drafts=not args.no_drafts))

    if args.strict and any(f.severity in ("critical", "high") for f in result.findings):
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
