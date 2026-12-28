from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from pathlib import Path

from .pipeline import PipelineError, query_count, run_pipeline


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="diulize",
        description="Normalize and query synthetic clinical data privately.",
    )
    commands = parser.add_subparsers(dest="command", required=True)

    run = commands.add_parser("run", help="ingest, normalize, and answer the brief")
    run.add_argument("--data-dir", required=True, type=Path, help="folder with the four CSV files")
    run.add_argument("--output-dir", type=Path, default=Path("output"))
    run.add_argument(
        "--shift-days",
        type=int,
        default=None,
        help="apply this test shift to every patient's dates (default: stable per-patient shifts)",
    )

    query = commands.add_parser("query", help="count patients without exposing records")
    query.add_argument("--database", type=Path, default=Path("output/diulize.sqlite"))
    query.add_argument("--kind", choices=("diagnosis", "drug", "lab"), required=True)
    query.add_argument("--value", required=True, help="diagnosis code, generic drug, or numeric lab threshold")
    query.add_argument("--operator", choices=("eq", "gt", "gte", "lt", "lte"), default="eq")
    query.add_argument("--code", help="required LOINC code for a lab query")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        if args.command == "run":
            report = run_pipeline(
                args.data_dir,
                args.output_dir,
                shift_days=args.shift_days,
            )
            summary = {
                key: report[key]
                for key in (
                    "product",
                    "patients_loaded",
                    "conditions_loaded",
                    "medications_loaded",
                    "observations_loaded",
                    "research_count",
                    "research_count_suppressed",
                    "canonical_unit_count",
                    "rows_rejected_or_removed",
                    "normalization_events",
                )
            }
            summary["database"] = str(
                (args.output_dir / "diulize.sqlite").resolve()
            )
            summary["report"] = str((args.output_dir / "report.json").resolve())
            print(json.dumps(summary, indent=2, ensure_ascii=True))
        else:
            result = query_count(
                args.database,
                args.kind,
                args.value,
                operator=args.operator,
                code=args.code,
            )
            print(json.dumps(result, indent=2, ensure_ascii=True))
        return 0
    except (PipelineError, OSError, sqlite3.Error) as exc:
        print(f"diulize: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
