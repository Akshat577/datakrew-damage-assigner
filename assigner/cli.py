"""Command-line entrypoint for the damage-to-part assigner."""

from __future__ import annotations

import argparse
import glob
import json
import sys
from pathlib import Path

from .core import ValidationError, assign_files


def _expand_inputs(inputs: list[str]) -> list[Path]:
    paths: list[Path] = []
    for item in inputs:
        matched = sorted(glob.glob(item))
        if matched:
            paths.extend(Path(m) for m in matched)
        else:
            paths.append(Path(item))
    return paths


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m assigner",
        description="Assign detected vehicle damages to car parts from photo JSON files.",
    )
    parser.add_argument(
        "inputs",
        nargs="+",
        help="Input photo JSON file(s) or glob patterns (e.g., photos/*.json).",
    )
    parser.add_argument(
        "--out",
        required=True,
        help="Path to write the output damage report JSON.",
    )
    parser.add_argument(
        "--min-score",
        type=float,
        default=0.20,
        help="Minimum detection score threshold (default: 0.20).",
    )
    parser.add_argument(
        "--min-secondary-share",
        type=float,
        default=0.15,
        help="Minimum damage overlap ratio to attach a secondary part (default: 0.15).",
    )
    args = parser.parse_args(argv)

    paths = _expand_inputs(args.inputs)
    if not paths:
        print("Error: no input files found.", file=sys.stderr)
        return 2

    try:
        report = assign_files(
            paths,
            min_score=args.min_score,
            min_secondary_share=args.min_secondary_share,
        )
    except ValidationError as exc:
        print(f"Validation error: {exc}", file=sys.stderr)
        return 1

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    summary = report["summary"]
    print(
        f"Wrote {out_path} ({summary['total_photos']} photos, "
        f"{summary['assigned_damages']}/{summary['total_damages']} damages assigned, "
        f"{summary['warnings_count']} warnings)"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
