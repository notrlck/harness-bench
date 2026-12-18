#!/usr/bin/env python3
"""Summarize coding-agent benchmark run logs (stdlib only).

Reads a JSONL file where each line is one task attempt for a model tier and
prints a comparison table with pass rate, average latency, average tokens, and
retries per task. Supports an optional Markdown table via --markdown.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_INPUT = ROOT / "runs" / "sample_results.jsonl"

REQUIRED_FIELDS = ("tier", "task_id", "passed", "latency_s", "tokens", "retries")


def _iter_jsonl(path: Path):
    with path.open("r", encoding="utf-8") as handle:
        for line_number, raw_line in enumerate(handle, start=1):
            line = raw_line.strip()
            if not line:
                continue
            try:
                value = json.loads(line)
            except json.JSONDecodeError as exc:
                raise ValueError(
                    f"{path.name}:{line_number}: invalid JSON: {exc.msg}"
                ) from exc
            if not isinstance(value, dict):
                raise ValueError(
                    f"{path.name}:{line_number}: each line must be a JSON object"
                )
            yield line_number, value


def load_results(path: Path) -> list[dict[str, Any]]:
    """Load and validate result rows from a JSONL file."""
    rows: list[dict[str, Any]] = []
    for line_number, record in _iter_jsonl(path):
        missing = [field for field in REQUIRED_FIELDS if field not in record]
        if missing:
            raise ValueError(
                f"{path.name}:{line_number}: missing required field(s): "
                + ", ".join(missing)
            )

        tier = record["tier"]
        task_id = record["task_id"]
        if not isinstance(tier, str) or not tier.strip():
            raise ValueError(
                f"{path.name}:{line_number}: 'tier' must be a non-empty string"
            )
        if not isinstance(task_id, str) or not task_id.strip():
            raise ValueError(
                f"{path.name}:{line_number}: 'task_id' must be a non-empty string"
            )
        if not isinstance(record["passed"], bool):
            raise ValueError(
                f"{path.name}:{line_number}: 'passed' must be a boolean"
            )
        for field in ("latency_s", "tokens", "retries"):
            value = record[field]
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise ValueError(
                    f"{path.name}:{line_number}: '{field}' must be numeric"
                )
            if value < 0:
                raise ValueError(
                    f"{path.name}:{line_number}: '{field}' must be non-negative"
                )
        for field in ("tokens", "retries"):
            if isinstance(record[field], float) and not record[field].is_integer():
                raise ValueError(
                    f"{path.name}:{line_number}: '{field}' must be an integer"
                )
        rows.append(record)

    if not rows:
        raise ValueError(f"{path.name}: results file contains no rows")
    return rows


def summarize(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Group rows by tier in first-seen order and compute tier metrics."""
    grouped: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        grouped.setdefault(row["tier"], []).append(row)

    summaries: list[dict[str, Any]] = []
    for tier, tier_rows in grouped.items():
        runs = len(tier_rows)
        passed = sum(1 for row in tier_rows if row["passed"])
        total_latency = sum(float(row["latency_s"]) for row in tier_rows)
        total_tokens = sum(float(row["tokens"]) for row in tier_rows)
        total_retries = sum(float(row["retries"]) for row in tier_rows)
        summaries.append(
            {
                "tier": tier,
                "runs": runs,
                "passed": passed,
                "pass_rate_pct": passed / runs * 100.0,
                "avg_latency_s": total_latency / runs,
                "avg_tokens": total_tokens / runs,
                "retries_per_task": total_retries / runs,
            }
        )
    return summaries


def _table_cells(summary: dict[str, Any]) -> list[str]:
    return [
        summary["tier"],
        f"{summary['passed']}/{summary['runs']}",
        f"{summary['pass_rate_pct']:.1f}%",
        f"{summary['avg_latency_s']:.1f}",
        f"{summary['avg_tokens']:.0f}",
        f"{summary['retries_per_task']:.2f}",
    ]


HEADERS = [
    "Tier",
    "Passed",
    "Pass Rate",
    "Avg Latency (s)",
    "Avg Tokens",
    "Retries / Task",
]


def render_ascii(summaries: list[dict[str, Any]]) -> str:
    rows = [_table_cells(summary) for summary in summaries]
    widths = [
        max(len(HEADERS[i]), *(len(row[i]) for row in rows))
        for i in range(len(HEADERS))
    ]
    separator = "+" + "+".join("-" * (width + 2) for width in widths) + "+"

    def render(row: list[str]) -> str:
        return (
            "| "
            + " | ".join(row[i].ljust(widths[i]) for i in range(len(HEADERS)))
            + " |"
        )

    lines = [separator, render(HEADERS), separator]
    lines.extend(render(row) for row in rows)
    lines.append(separator)
    return "\n".join(lines)


def render_markdown(summaries: list[dict[str, Any]]) -> str:
    lines = [
        "| " + " | ".join(HEADERS) + " |",
        "| " + " | ".join("---" for _ in HEADERS) + " |",
    ]
    for summary in summaries:
        lines.append("| " + " | ".join(_table_cells(summary)) + " |")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Summarize coding-agent benchmark results from JSONL."
    )
    parser.add_argument(
        "--input",
        type=Path,
        default=DEFAULT_INPUT,
        help="Path to results JSONL (default: runs/sample_results.jsonl)",
    )
    parser.add_argument(
        "--markdown",
        action="store_true",
        help="Print a Markdown table instead of an ASCII table",
    )
    args = parser.parse_args(argv)

    try:
        rows = load_results(args.input)
        summaries = summarize(rows)
    except (OSError, ValueError, KeyError) as exc:
        print(f"summarize: error: {exc}", file=sys.stderr)
        return 2

    if args.markdown:
        print(render_markdown(summaries))
    else:
        print(render_ascii(summaries))
    return 0


if __name__ == "__main__":
    sys.exit(main())
