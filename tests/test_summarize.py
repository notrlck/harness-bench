"""Unit tests for bench/summarize.py (stdlib unittest only)."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from bench import summarize  # noqa: E402


def write_jsonl(path: Path, rows: list[dict]) -> None:
    path.write_text(
        "\n".join(json.dumps(row) for row in rows) + "\n",
        encoding="utf-8",
    )


class StatisticsTests(unittest.TestCase):
    def test_wilson_interval_known_values(self) -> None:
        low, high = summarize.wilson_interval(4, 6)
        self.assertAlmostEqual(low, 30.0, places=1)
        self.assertAlmostEqual(high, 90.3, places=1)
        low, high = summarize.wilson_interval(6, 6)
        self.assertAlmostEqual(low, 61.0, places=1)
        self.assertAlmostEqual(high, 100.0, places=1)
        low, high = summarize.wilson_interval(0, 10)
        self.assertEqual(low, 0.0)
        self.assertGreater(high, 0.0)
        self.assertLess(high, 100.0)
        low, high = summarize.wilson_interval(10, 10)
        self.assertLess(low, 100.0)
        self.assertEqual(high, 100.0)

    def test_wilson_interval_rejects_invalid_counts(self) -> None:
        for passed, runs in ((-1, 5), (6, 5), (0, 0), (1, 0)):
            with self.subTest(passed=passed, runs=runs):
                with self.assertRaises(ValueError):
                    summarize.wilson_interval(passed, runs)

    def test_mcnemar_exact_values(self) -> None:
        self.assertEqual(summarize.mcnemar_exact(0, 0), 1.0)
        self.assertAlmostEqual(summarize.mcnemar_exact(0, 2), 0.5)
        self.assertAlmostEqual(summarize.mcnemar_exact(2, 0), 0.5)
        self.assertAlmostEqual(summarize.mcnemar_exact(1, 1), 1.0)
        self.assertAlmostEqual(summarize.mcnemar_exact(0, 5), 0.0625)
        self.assertAlmostEqual(summarize.mcnemar_exact(5, 0), 0.0625)
        self.assertAlmostEqual(summarize.mcnemar_exact(10, 0), 2 * 0.5**10)
        self.assertLess(summarize.mcnemar_exact(10, 0), 0.05)
        with self.assertRaises(ValueError):
            summarize.mcnemar_exact(-1, 2)


class SampleReportTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.task_doc = summarize.load_tasks(ROOT / "tasks" / "tasks.json")
        cls.rows = summarize.load_results(ROOT / "runs" / "sample_results.jsonl")
        cls.report = summarize.build_report(cls.rows, cls.task_doc)

    def test_sample_tier_metrics(self) -> None:
        fast, reasoning = self.report["tiers"]
        self.assertEqual(self.report["suite"], "clean-room-coding-agent-v1")
        self.assertEqual(self.report["tasks_per_tier"], 6)
        self.assertEqual(fast["tier"], "fast")
        self.assertEqual(fast["runs"], 6)
        self.assertEqual(fast["passed"], 4)
        self.assertAlmostEqual(fast["pass_rate_pct"], 66.6667, places=3)
        self.assertAlmostEqual(fast["avg_latency_s"], 14.7833, places=3)
        self.assertAlmostEqual(fast["avg_tokens"], 1903.3333, places=3)
        self.assertEqual(fast["total_tokens"], 11420)
        self.assertEqual(fast["tokens_per_pass"], 2855.0)
        self.assertAlmostEqual(fast["retries_per_task"], 0.5)
        self.assertEqual(fast["total_retries"], 3)

        self.assertEqual(reasoning["tier"], "reasoning")
        self.assertEqual(reasoning["runs"], 6)
        self.assertEqual(reasoning["passed"], 6)
        self.assertAlmostEqual(reasoning["pass_rate_pct"], 100.0)
        self.assertAlmostEqual(reasoning["avg_latency_s"], 38.7833, places=3)
        self.assertEqual(reasoning["total_tokens"], 37050)
        self.assertEqual(reasoning["tokens_per_pass"], 6175.0)
        self.assertAlmostEqual(reasoning["retries_per_task"], 0.1667, places=3)
        self.assertEqual(reasoning["total_retries"], 1)

    def test_sample_paired_comparison(self) -> None:
        self.assertEqual(len(self.report["comparisons"]), 1)
        comparison = self.report["comparisons"][0]
        self.assertEqual(comparison["tier_a"], "fast")
        self.assertEqual(comparison["tier_b"], "reasoning")
        self.assertEqual(comparison["tasks"], 6)
        self.assertEqual(comparison["tier_a_only_pass"], 0)
        self.assertEqual(comparison["tier_b_only_pass"], 2)
        self.assertEqual(comparison["both_pass"], 4)
        self.assertEqual(comparison["both_fail"], 0)
        self.assertAlmostEqual(comparison["mcnemar_p"], 0.5)
        self.assertFalse(comparison["significant"])

    def test_ascii_render(self) -> None:
        output = summarize.render_ascii(self.report)
        self.assertIn("Pass Rate (95% CI)", output)
        self.assertIn("Tokens / Pass", output)
        self.assertIn("66.7% (30.0-90.3)", output)
        self.assertIn("100.0% (61.0-100.0)", output)
        self.assertIn("2855", output)
        self.assertIn("6175", output)
        self.assertIn("fast vs reasoning", output)
        self.assertIn("p=0.500 (not significant at 0.05)", output)
        self.assertIn("Wilson 95% intervals are wide", output)
        table_lines = output.split("\n\n", 1)[0].splitlines()
        self.assertGreaterEqual(len(table_lines), 6)
        self.assertEqual(len({len(line) for line in table_lines}), 1)
        for line in table_lines:
            self.assertTrue(line.startswith(("+", "|")))
            self.assertTrue(line.endswith(("+", "|")))

    def test_markdown_render(self) -> None:
        output = summarize.render_markdown(self.report)
        self.assertIn("## Coding-agent benchmark summary", output)
        self.assertIn("| Tier | Passed | Pass Rate (95% CI) |", output)
        self.assertIn("| fast | 4/6 | 66.7% (30.0-90.3) |", output)
        self.assertIn("| reasoning | 6/6 | 100.0% (61.0-100.0) |", output)
        self.assertIn(
            "| fast | reasoning | 6 | 0 | 2 | 0.500 | not significant |",
            output,
        )
        self.assertIn("### Paired comparisons", output)

    def test_json_fields(self) -> None:
        payload = json.loads(json.dumps(self.report))
        self.assertEqual(payload["alpha"], 0.05)
        for tier in payload["tiers"]:
            expected = {
                "tier",
                "runs",
                "passed",
                "pass_rate_pct",
                "pass_rate_ci95_low_pct",
                "pass_rate_ci95_high_pct",
                "avg_latency_s",
                "avg_tokens",
                "total_tokens",
                "tokens_per_pass",
                "retries_per_task",
                "total_retries",
            }
            self.assertTrue(expected.issubset(tier.keys()))


class ValidationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.task_doc = summarize.load_tasks(ROOT / "tasks" / "tasks.json")
        cls.rows = summarize.load_results(ROOT / "runs" / "sample_results.jsonl")
        cls.tasks = cls.task_doc["tasks"]

    def copy_rows(self) -> list[dict]:
        return [dict(row) for row in self.rows]

    def test_unknown_task_id_rejected(self) -> None:
        rows = self.copy_rows()
        rows[0]["task_id"] = "task-999"
        with self.assertRaisesRegex(ValueError, "unknown task_id 'task-999'"):
            summarize.validate_dataset(rows, self.tasks)

    def test_mismatched_metadata_rejected(self) -> None:
        rows = self.copy_rows()
        rows[0]["category"] = "cli"
        with self.assertRaisesRegex(ValueError, "does not match suite category"):
            summarize.validate_dataset(rows, self.tasks)

        rows = self.copy_rows()
        rows[0]["difficulty"] = "hard"
        with self.assertRaisesRegex(ValueError, "does not match suite difficulty"):
            summarize.validate_dataset(rows, self.tasks)

    def test_duplicate_run_id_rejected(self) -> None:
        rows = self.copy_rows()
        rows[1]["run_id"] = rows[0]["run_id"]
        with self.assertRaisesRegex(ValueError, "duplicate run_id"):
            summarize.validate_dataset(rows, self.tasks)

    def test_duplicate_tier_task_rejected(self) -> None:
        rows = self.copy_rows()
        rows.append(dict(rows[0], run_id="run-extra"))
        with self.assertRaisesRegex(ValueError, "duplicate attempt"):
            summarize.validate_dataset(rows, self.tasks)

    def test_mismatched_task_sets_rejected(self) -> None:
        rows = [row for row in self.copy_rows() if row["run_id"] != "run-012"]
        with self.assertRaisesRegex(ValueError, "missing: task-006"):
            summarize.validate_dataset(rows, self.tasks)

        rows = [row for row in self.copy_rows() if row["run_id"] != "run-006"]
        with self.assertRaisesRegex(ValueError, "extra: task-006"):
            summarize.validate_dataset(rows, self.tasks)

    def test_load_results_rejects_bad_values(self) -> None:
        valid = {
            "tier": "fast",
            "task_id": "task-001",
            "passed": True,
            "latency_s": 1.0,
            "tokens": 10,
            "retries": 0,
        }
        cases = [
            ({**valid, "latency_s": -1}, "non-negative"),
            ({**valid, "latency_s": float("nan")}, "finite"),
            ({**valid, "tokens": float("inf")}, "finite"),
            ({**valid, "tokens": 10.5}, "must be an integer"),
            ({**valid, "retries": -1}, "non-negative"),
            ({**valid, "tokens": True}, "must be numeric"),
            ({**valid, "passed": "yes"}, "must be a boolean"),
            ({**valid, "tier": ""}, "non-empty string"),
        ]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "results.jsonl"
            for row, pattern in cases:
                with self.subTest(pattern=pattern):
                    write_jsonl(path, [row])
                    with self.assertRaisesRegex(ValueError, pattern):
                        summarize.load_results(path)

    def test_load_results_requires_fields_and_nonempty(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "results.jsonl"
            write_jsonl(path, [{"tier": "fast", "task_id": "task-001"}])
            with self.assertRaisesRegex(ValueError, "missing required field"):
                summarize.load_results(path)
            path.write_text("\n\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "contains no rows"):
                summarize.load_results(path)

    def test_load_tasks_validation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "tasks.json"
            cases = [
                ({"tasks": []}, "non-empty 'tasks' list"),
                ({"tasks": [{"id": ""}]}, "non-empty string 'id'"),
                ({"tasks": [{"id": "a"}, {"id": "a"}]}, "duplicate task id"),
                ({"suite": "", "tasks": [{"id": "a"}]}, "'suite' must be"),
            ]
            for payload, pattern in cases:
                with self.subTest(pattern=pattern):
                    path.write_text(json.dumps(payload), encoding="utf-8")
                    with self.assertRaisesRegex(ValueError, pattern):
                        summarize.load_tasks(path)


class EdgeCaseTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.task_doc = summarize.load_tasks(ROOT / "tasks" / "tasks.json")
        cls.tasks = cls.task_doc["tasks"]

    def make_rows(self, passed_flags: list[bool]) -> list[dict]:
        rows = []
        for index, passed in enumerate(passed_flags, start=1):
            rows.append(
                {
                    "run_id": f"run-{index}",
                    "tier": "solo",
                    "task_id": f"task-{index:03d}",
                    "category": "cat",
                    "difficulty": "easy",
                    "passed": passed,
                    "latency_s": 2.0,
                    "tokens": 100,
                    "retries": 0,
                }
            )
        return rows

    def test_tokens_per_pass_none_when_all_fail(self) -> None:
        tasks = {"task-001": {"id": "task-001", "category": "cat", "difficulty": "easy"}}
        rows = self.make_rows([False])
        report = summarize.build_report(rows, {"suite": "solo-suite", "tasks": tasks})
        self.assertIsNone(report["tiers"][0]["tokens_per_pass"])
        self.assertEqual(report["comparisons"], [])
        ascii_output = summarize.render_ascii(report)
        self.assertIn("n/a", ascii_output)
        self.assertIn("(none; single tier)", ascii_output)
        markdown_output = summarize.render_markdown(report)
        self.assertIn("None (single tier).", markdown_output)
        self.assertIn("| n/a |", markdown_output)

    def test_single_tier_no_comparisons(self) -> None:
        tasks = {"task-001": {"id": "task-001"}}
        rows = self.make_rows([True])
        report = summarize.build_report(rows, {"suite": "solo-suite", "tasks": tasks})
        self.assertEqual(report["comparisons"], [])
        self.assertEqual(report["tiers"][0]["tokens_per_pass"], 100.0)

    def test_three_tiers_pairwise_comparisons(self) -> None:
        tasks = {
            "task-001": {"id": "task-001"},
            "task-002": {"id": "task-002"},
        }
        rows = []
        for tier, flags in (
            ("a", [True, False]),
            ("b", [True, True]),
            ("c", [False, False]),
        ):
            for index, passed in enumerate(flags, start=1):
                rows.append(
                    {
                        "run_id": f"{tier}-{index}",
                        "tier": tier,
                        "task_id": f"task-{index:03d}",
                        "passed": passed,
                        "latency_s": 1.0,
                        "tokens": 50,
                        "retries": 0,
                    }
                )
        report = summarize.build_report(rows, {"suite": "three", "tasks": tasks})
        self.assertEqual(len(report["comparisons"]), 3)
        pairs = {(c["tier_a"], c["tier_b"]): c for c in report["comparisons"]}
        self.assertEqual(pairs[("a", "b")]["tier_b_only_pass"], 1)
        self.assertEqual(pairs[("b", "c")]["tier_a_only_pass"], 2)
        self.assertEqual(pairs[("b", "c")]["tier_b_only_pass"], 0)
        self.assertEqual(pairs[("b", "c")]["mcnemar_p"], 0.5)


class CliTests(unittest.TestCase):
    def run_cli(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, str(ROOT / "bench" / "summarize.py"), *args],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            encoding="utf-8",
        )

    def test_cli_outputs(self) -> None:
        ascii_result = self.run_cli()
        self.assertEqual(ascii_result.returncode, 0, ascii_result.stderr)
        self.assertIn("Tokens / Pass", ascii_result.stdout)
        self.assertIn("fast vs reasoning", ascii_result.stdout)

        markdown_result = self.run_cli("--markdown")
        self.assertEqual(markdown_result.returncode, 0, markdown_result.stderr)
        self.assertIn("## Coding-agent benchmark summary", markdown_result.stdout)
        self.assertIn("| fast | 4/6 |", markdown_result.stdout)

        json_result = self.run_cli("--json")
        self.assertEqual(json_result.returncode, 0, json_result.stderr)
        payload = json.loads(json_result.stdout)
        self.assertEqual(len(payload["tiers"]), 2)
        self.assertEqual(payload["comparisons"][0]["mcnemar_p"], 0.5)

    def test_cli_error_exit_code(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "bad.jsonl"
            path.write_text("{not json}\n", encoding="utf-8")
            result = self.run_cli("--input", str(path))
            self.assertEqual(result.returncode, 2)
            self.assertIn("summarize: error:", result.stderr)

            task_path = Path(tmp) / "tasks.json"
            task_path.write_text(json.dumps({"tasks": []}), encoding="utf-8")
            result = self.run_cli("--tasks", str(task_path))
            self.assertEqual(result.returncode, 2)
            self.assertIn("summarize: error:", result.stderr)


if __name__ == "__main__":
    unittest.main()
