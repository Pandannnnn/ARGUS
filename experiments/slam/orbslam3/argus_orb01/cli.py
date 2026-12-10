"""Command line for the M3-ORB01 spike tools."""

import argparse
import json
from pathlib import Path

from argus_orb01 import settings


def _settings(args: argparse.Namespace) -> int:
    overrides = dict(kv.split("=", 1) for kv in args.set)
    text, meta = settings.render(args.calibration, overrides)
    args.out.write_text(text)
    args.out.with_suffix(".json").write_text(json.dumps(meta, indent=2) + "\n")
    print(f"settings: {args.out} ({meta['settings_sha256']})")
    return 0


def _analyze(args: argparse.Namespace) -> int:
    from argus_orb01 import analysis  # numpy and argus_contracts: run under `uv run`

    report = analysis.analyze(args.run, args.calibration, sample_every=args.sample_every)
    out = args.out or args.run / "analysis.json"
    out.write_text(json.dumps(report, indent=2) + "\n")
    print(analysis.summary_text(report))
    print(f"analysis: {out}")
    return 0 if report["verdict"]["contract_records_valid"] else 1


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="orb01.py", description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("settings", help="ORB-SLAM3 settings YAML from a rig calibration.json")
    s.add_argument("--calibration", type=Path, required=True)
    s.add_argument("--out", type=Path, required=True)
    s.add_argument(
        "--set", action="append", default=[], metavar="KEY=VALUE", help="tuning override"
    )
    s.set_defaults(func=_settings)
    a = sub.add_parser("analyze", help="check a probe run against the common pose contract")
    a.add_argument("run", type=Path)
    a.add_argument("--calibration", type=Path, required=True)
    a.add_argument("--out", type=Path)
    a.add_argument(
        "--sample-every",
        type=int,
        default=1,
        help="validate every Nth batch as contract records (all batches are checked natively)",
    )
    a.set_defaults(func=_analyze)
    args = p.parse_args(argv)
    return args.func(args)
