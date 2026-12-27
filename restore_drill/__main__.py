"""Command line. Exit codes: 0 all checks passed, 1 a check failed, 2 the drill could not run."""

import argparse
import json
import math
import sys
from pathlib import Path

from restore_drill.drill import run_drill
from restore_drill.sample import write_sample


def main(argv: list[str] | None = None) -> int:
    # argparse exits with code 2 on bad arguments, which matches "the drill could not run".
    parser = argparse.ArgumentParser(prog="restore_drill")
    commands = parser.add_subparsers(dest="command", required=True)
    sample = commands.add_parser("sample", help="write fake data to back up")
    sample.add_argument("--out", type=Path, required=True, metavar="DIR")
    run = commands.add_parser("run", help="restore the latest snapshot and check it")
    # Default: a daily backup plus two hours for a late start.
    run.add_argument("--max-age-hours", type=positive_hours, default=26, metavar="N")
    run.add_argument("--report", type=Path, metavar="FILE", help="also write the report here")
    args = parser.parse_args(argv)

    try:
        if args.command == "sample":
            write_sample(args.out)
            return 0
        return run_and_report(args.max_age_hours, args.report)
    except OSError as error:
        print(f"error: {error}", file=sys.stderr)
        return 2


def run_and_report(max_age_hours: float, report_file: Path | None) -> int:
    report = run_drill(max_age_hours)
    text = json.dumps(report, indent=2)
    print(text)
    if report_file:
        report_file.write_text(text + "\n")
    if report["error"]:
        return 2
    return 0 if report["ok"] else 1


def positive_hours(text: str) -> float:
    hours = float(text)
    # float() also accepts "inf", which would turn the age check off, and "nan".
    if not math.isfinite(hours) or hours <= 0:
        raise argparse.ArgumentTypeError("must be a number above 0")
    return hours


if __name__ == "__main__":
    sys.exit(main())
