#!/usr/bin/env python3
"""Summarize coding-agent benchmark logs with paired statistics (stdlib only).

Reads a JSONL results file where each line is one task attempt for a model
tier. Results are validated against the task suite in tasks/tasks.json and
summarized into a comparison table with:

* pass rate with a Wilson 95% confidence interval
* average latency and token usage
* total tokens per passed task (cost per solve)
* retries per task
* exact two-sided McNemar test for every pair of tiers on matched tasks

Output formats: default ASCII table (with context and paired comparisons),
`--markdown`, or `--json`. Exit 0 on success, 2 on input/configuration errors.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from itertools import combinations
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_INPUT = ROOT / "runs" / "sample_results.jsonl"
DEFAULT_TASKS = ROOT / "tasks" / "tasks.json"

WILSON_Z = 1.959963984540054
ALPHA = 0.05
REQUIRED_FIELDS = ("tier", "task_id", "passed", "latency_s", "tokens", "retries")

HEADERS = [
    "Tier",
    "Passed",
    "Pass Rate (95% CI)",
    "Avg Latency (s)",
    "Avg Tokens",
    "Tokens / Pass",
    "Retries / Task",
]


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


def load_tasks(path: Path) -> dict[str, Any]:
    """Load and validate a task suite JSON file."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ValueError(f"{path.name}: invalid JSON: {exc.msg}") from exc
    if not isinstance(data, dict):
        raise ValueError(f"{path.name}: task file must be a JSON object")
    raw_tasks = data.get("tasks")
    if not isinstance(raw_tasks, list) or not raw_tasks:
        raise ValueError(f"{path.name}: task file must define a non-empty 'tasks' list")

    tasks: dict[str, dict[str, Any]] = {}
    for index, task in enumerate(raw_tasks):
        if not isinstance(task, dict):
            raise ValueError(f"{path.name}: tasks[{index}] must be an object")
        task_id = task.get("id")
        if not isinstance(task_id, str) or not task_id.strip():
            raise ValueError(
                f"{path.name}: tasks[{index}] must have a non-empty string 'id'"
            )
        if task_id in tasks:
            raise ValueError(f"{path.name}: duplicate task id '{task_id}'")
        for field in ("category", "difficulty"):
            if field in task and (
                not isinstance(task[field], str) or not task[field].strip()
            ):
                raise ValueError(
                    f"{path.name}: task '{task_id}' field '{field}' must be a non-empty string"
                )
        tasks[task_id] = task

    suite = data.get("suite", "unnamed")
    if not isinstance(suite, str) or not suite.strip():
        raise ValueError(f"{path.name}: 'suite' must be a non-empty string")
    return {"suite": suite, "tasks": tasks}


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
            if not math.isfinite(float(value)):
                raise ValueError(
                    f"{path.name}:{line_number}: '{field}' must be finite"
                )
            if value < 0:
                raise ValueError(
                    f"{path.name}:{line_number}: '{field}' must be non-negative"
                )
        for field in ("tokens", "retries"):
            value = record[field]
            if isinstance(value, float) and not value.is_integer():
                raise ValueError(
                    f"{path.name}:{line_number}: '{field}' must be an integer"
                )
        for field in ("run_id", "category", "difficulty"):
            if field in record and (
                not isinstance(record[field], str) or not record[field].strip()
            ):
                raise ValueError(
                    f"{path.name}:{line_number}: '{field}' must be a non-empty string when present"
                )
        rows.append(record)

    if not rows:
        raise ValueError(f"{path.name}: results file contains no rows")
    return rows


def validate_dataset(rows: list[dict[str, Any]], tasks: dict[str, dict[str, Any]]) -> None:
    """Check result rows against task definitions and paired-tier invariants."""
    if not rows:
        raise ValueError("results contain no rows")

    seen_run_ids: set[str] = set()
    seen_pairs: set[tuple[str, str]] = set()
    tier_tasks: dict[str, set[str]] = {}

    for index, row in enumerate(rows, start=1):
        tier = row["tier"]
        task_id = row["task_id"]
        if task_id not in tasks:
            raise ValueError(
                f"row {index}: unknown task_id '{task_id}' not defined in tasks file"
            )
        task = tasks[task_id]
        for field in ("category", "difficulty"):
            if field in row and field in task and row[field] != task[field]:
                raise ValueError(
                    f"row {index}: task '{task_id}' {field} '{row[field]}' "
                    f"does not match suite {field} '{task[field]}'"
                )

        if "run_id" in row:
            run_id = row["run_id"]
            if run_id in seen_run_ids:
                raise ValueError(f"row {index}: duplicate run_id '{run_id}'")
            seen_run_ids.add(run_id)

        pair = (tier, task_id)
        if pair in seen_pairs:
            raise ValueError(
                f"row {index}: duplicate attempt for tier '{tier}' and task '{task_id}'; "
                "one attempt per tier/task is required for paired comparison"
            )
        seen_pairs.add(pair)
        tier_tasks.setdefault(tier, set()).add(task_id)

    tier_order = list(tier_tasks)
    if len(tier_order) > 1:
        base_tier = tier_order[0]
        base_tasks = tier_tasks[base_tier]
        for tier in tier_order[1:]:
            current = tier_tasks[tier]
            if current != base_tasks:
                missing = sorted(base_tasks - current)
                extra = sorted(current - base_tasks)
                parts = []
                if missing:
                    parts.append("missing: " + ", ".join(missing))
                if extra:
                    parts.append("extra: " + ", ".join(extra))
                raise ValueError(
                    f"tier '{tier}' does not cover the same tasks as tier "
                    f"'{base_tier}' ({'; '.join(parts)})"
                )


def wilson_interval(passed: int, runs: int, z: float = WILSON_Z) -> tuple[float, float]:
    """Return the Wilson score interval as percentages (0-100)."""
    if runs <= 0:
        raise ValueError("runs must be positive")
    if passed < 0 or passed > runs:
        raise ValueError("passed must be between 0 and runs")
    p = passed / runs
    z2 = z * z
    denominator = 1.0 + z2 / runs
    center = (p + z2 / (2.0 * runs)) / denominator
    margin = (
        z
        * math.sqrt((p * (1.0 - p) / runs) + (z2 / (4.0 * runs * runs)))
        / denominator
    )
    low = max(0.0, center - margin) * 100.0
    high = min(1.0, center + margin) * 100.0
    if passed == 0:
        low = 0.0
    if passed == runs:
        high = 100.0
    return low, high


def mcnemar_exact(tier_a_only_pass: int, tier_b_only_pass: int) -> float:
    """Exact two-sided McNemar p-value for discordant pair counts."""
    if tier_a_only_pass < 0 or tier_b_only_pass < 0:
        raise ValueError("discordant counts must be non-negative")
    discordant = tier_a_only_pass + tier_b_only_pass
    if discordant == 0:
        return 1.0
    tail = sum(
        math.comb(discordant, i) for i in range(min(tier_a_only_pass, tier_b_only_pass) + 1)
    ) * (0.5 ** discordant)
    return min(1.0, 2.0 * tail)


def summarize_tiers(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Group rows by tier in first-seen order and compute per-tier metrics."""
    grouped: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        grouped.setdefault(row["tier"], []).append(row)

    summaries: list[dict[str, Any]] = []
    for tier, tier_rows in grouped.items():
        runs = len(tier_rows)
        passed = sum(1 for row in tier_rows if row["passed"])
        total_latency = sum(float(row["latency_s"]) for row in tier_rows)
        total_tokens = sum(int(row["tokens"]) for row in tier_rows)
        total_retries = sum(int(row["retries"]) for row in tier_rows)
        ci_low, ci_high = wilson_interval(passed, runs)
        summaries.append(
            {
                "tier": tier,
                "runs": runs,
                "passed": passed,
                "pass_rate_pct": passed / runs * 100.0,
                "pass_rate_ci95_low_pct": ci_low,
                "pass_rate_ci95_high_pct": ci_high,
                "avg_latency_s": total_latency / runs,
                "avg_tokens": total_tokens / runs,
                "total_tokens": total_tokens,
                "tokens_per_pass": (total_tokens / passed) if passed else None,
                "retries_per_task": total_retries / runs,
                "total_retries": total_retries,
            }
        )
    return summaries


def compare_tiers(rows: list[dict[str, Any]], tier_order: list[str]) -> list[dict[str, Any]]:
    """Compute exact McNemar comparisons for every pair of tiers."""
    pass_maps: dict[str, dict[str, bool]] = {tier: {} for tier in tier_order}
    for row in rows:
        pass_maps[row["tier"]][row["task_id"]] = row["passed"]

    comparisons: list[dict[str, Any]] = []
    for tier_a, tier_b in combinations(tier_order, 2):
        map_a = pass_maps[tier_a]
        map_b = pass_maps[tier_b]
        shared_tasks = sorted(set(map_a) & set(map_b))
        a_only = sum(1 for task_id in shared_tasks if map_a[task_id] and not map_b[task_id])
        b_only = sum(1 for task_id in shared_tasks if not map_a[task_id] and map_b[task_id])
        both_pass = sum(1 for task_id in shared_tasks if map_a[task_id] and map_b[task_id])
        both_fail = sum(1 for task_id in shared_tasks if not map_a[task_id] and not map_b[task_id])
        p_value = mcnemar_exact(a_only, b_only)
        comparisons.append(
            {
                "tier_a": tier_a,
                "tier_b": tier_b,
                "tasks": len(shared_tasks),
                "tier_a_only_pass": a_only,
                "tier_b_only_pass": b_only,
                "both_pass": both_pass,
                "both_fail": both_fail,
                "mcnemar_p": p_value,
                "significant": p_value < ALPHA,
            }
        )
    return comparisons


def build_report(rows: list[dict[str, Any]], task_doc: dict[str, Any]) -> dict[str, Any]:
    """Validate rows and build the full structured report."""
    validate_dataset(rows, task_doc["tasks"])
    summaries = summarize_tiers(rows)
    tier_order = [summary["tier"] for summary in summaries]
    comparisons = compare_tiers(rows, tier_order)
    tasks_per_tier = summaries[0]["runs"]
    return {
        "suite": task_doc["suite"],
        "tasks_per_tier": tasks_per_tier,
        "alpha": ALPHA,
        "tiers": summaries,
        "comparisons": comparisons,
    }


def _table_cells(summary: dict[str, Any]) -> list[str]:
    tokens_per_pass = summary["tokens_per_pass"]
    return [
        summary["tier"],
        f"{summary['passed']}/{summary['runs']}",
        f"{summary['pass_rate_pct']:.1f}% "
        f"({summary['pass_rate_ci95_low_pct']:.1f}-{summary['pass_rate_ci95_high_pct']:.1f})",
        f"{summary['avg_latency_s']:.1f}",
        f"{summary['avg_tokens']:.0f}",
        "n/a" if tokens_per_pass is None else f"{tokens_per_pass:.0f}",
        f"{summary['retries_per_task']:.2f}",
    ]


def render_ascii(report: dict[str, Any]) -> str:
    rows = [_table_cells(summary) for summary in report["tiers"]]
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
    lines.append("")
    lines.append(
        f"Suite: {report['suite']} | tasks per tier: {report['tasks_per_tier']} "
        f"| tiers: {len(report['tiers'])}"
    )
    lines.append("Paired comparisons (exact two-sided McNemar, alpha=0.05):")
    if not report["comparisons"]:
        lines.append("  (none; single tier)")
    for comparison in report["comparisons"]:
        verdict = "significant" if comparison["significant"] else "not significant"
        lines.append(
            f"  {comparison['tier_a']} vs {comparison['tier_b']}: "
            f"{comparison['tier_a_only_pass']} {comparison['tier_a']}-only pass(es), "
            f"{comparison['tier_b_only_pass']} {comparison['tier_b']}-only pass(es), "
            f"p={comparison['mcnemar_p']:.3f} ({verdict} at 0.05)"
        )
    lines.append(
        f"Note: with {report['tasks_per_tier']} paired tasks, Wilson 95% intervals "
        "are wide; exact McNemar uses only discordant pairs."
    )
    return "\n".join(lines)


def render_markdown(report: dict[str, Any]) -> str:
    lines = [
        "## Coding-agent benchmark summary",
        "",
        f"- **Suite:** `{report['suite']}`",
        f"- **Tasks per tier:** {report['tasks_per_tier']}",
        f"- **Tiers:** {len(report['tiers'])}",
        "",
        "| " + " | ".join(HEADERS) + " |",
        "| " + " | ".join("---" for _ in HEADERS) + " |",
    ]
    for summary in report["tiers"]:
        lines.append("| " + " | ".join(_table_cells(summary)) + " |")

    lines.extend(["", "### Paired comparisons", ""])
    if not report["comparisons"]:
        lines.append("None (single tier).")
    else:
        lines.append(
            "Exact two-sided McNemar test on matched tasks (alpha = 0.05):"
        )
        lines.append("")
        lines.append("| Tier A | Tier B | Tasks | A-only passes | B-only passes | p-value | At alpha 0.05 |")
        lines.append("| --- | --- | ---: | ---: | ---: | ---: | --- |")
        for comparison in report["comparisons"]:
            verdict = "significant" if comparison["significant"] else "not significant"
            lines.append(
                f"| {comparison['tier_a']} | {comparison['tier_b']} "
                f"| {comparison['tasks']} "
                f"| {comparison['tier_a_only_pass']} "
                f"| {comparison['tier_b_only_pass']} "
                f"| {comparison['mcnemar_p']:.3f} | {verdict} |"
            )
    lines.extend(
        [
            "",
            f"_Note: with {report['tasks_per_tier']} paired tasks, Wilson 95% intervals "
            "are wide; exact McNemar uses only discordant pairs._",
        ]
    )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Summarize coding-agent benchmark results with paired statistics."
    )
    parser.add_argument(
        "--input",
        type=Path,
        default=DEFAULT_INPUT,
        help="Path to results JSONL (default: runs/sample_results.jsonl)",
    )
    parser.add_argument(
        "--tasks",
        type=Path,
        default=DEFAULT_TASKS,
        help="Path to task suite JSON (default: tasks/tasks.json)",
    )
    output_group = parser.add_mutually_exclusive_group()
    output_group.add_argument(
        "--markdown",
        action="store_true",
        help="Print a Markdown report instead of an ASCII table",
    )
    output_group.add_argument(
        "--json",
        action="store_true",
        help="Print the structured report as JSON",
    )
    args = parser.parse_args(argv)

    try:
        task_doc = load_tasks(args.tasks)
        rows = load_results(args.input)
        report = build_report(rows, task_doc)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print(f"summarize: error: {exc}", file=sys.stderr)
        return 2

    if args.json:
        print(json.dumps(report, indent=2))
    elif args.markdown:
        print(render_markdown(report))
    else:
        print(render_ascii(report))
    return 0


if __name__ == "__main__":
    sys.exit(main())
