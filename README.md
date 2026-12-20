[![CI](https://github.com/notrlck/harness-bench/actions/workflows/ci.yml/badge.svg)](https://github.com/notrlck/harness-bench/actions/workflows/ci.yml)

# harness-bench

A small, clean-room benchmark harness for comparing coding agents side by side with objective numbers and honest statistics instead of anecdotes. It defines a compact suite of deterministic coding tasks, validates run logs against that suite, and summarizes paired results across model tiers or harnesses.

## What It Measures

| Metric | Definition | Why it matters |
| --- | --- | --- |
| Pass rate (95% CI) | Passed attempts divided by total attempts, with a Wilson score 95% confidence interval | Primary quality signal with uncertainty shown instead of a false-precision point estimate |
| Average latency | Mean wall-clock seconds per task attempt | Reveals the speed cost of deeper reasoning or extra tool use |
| Average tokens | Mean token usage per task attempt | Connects quality and time to cost and context pressure |
| Tokens / pass | Total tokens spent in the tier divided by passed tasks (`n/a` if none passed) | Cost per solved task, not just cost per attempt |
| Retries / task | Mean recorded retry count per task attempt | Captures flakiness and the operational cost of recovering from failures |
| Paired exact McNemar | Two-sided exact binomial test on discordant tier pairs (A passes/B fails vs A fails/B passes) | Tests whether one tier's pass/fail pattern differs beyond what small samples explain |

A faster tier is not automatically better if its pass rate drops, and a reasoning tier is not automatically better if its latency and token cost explode. This repository keeps those trade-offs and their uncertainty visible in one table.

## Quick Start

Summarize the bundled synthetic sample runs as an ASCII table with paired statistics:

```bash
python3 bench/summarize.py
```

Print a Markdown report instead:

```bash
python3 bench/summarize.py --markdown
```

Print the structured report as JSON:

```bash
python3 bench/summarize.py --json
```

Summarize a different results file or task suite:

```bash
python3 bench/summarize.py --input path/to/results.jsonl --tasks path/to/tasks.json --markdown
```

The bundled [sample results](runs/sample_results.jsonl) are synthetic and compare a `fast` tier against a `reasoning` tier:

```text
+-----------+--------+---------------------+-----------------+------------+---------------+----------------+
| Tier      | Passed | Pass Rate (95% CI)  | Avg Latency (s) | Avg Tokens | Tokens / Pass | Retries / Task |
+-----------+--------+---------------------+-----------------+------------+---------------+----------------+
| fast      | 4/6    | 66.7% (30.0-90.3)   | 14.8            | 1903       | 2855          | 0.50           |
| reasoning | 6/6    | 100.0% (61.0-100.0) | 38.8            | 6175       | 6175          | 0.17           |
+-----------+--------+---------------------+-----------------+------------+---------------+----------------+

Suite: clean-room-coding-agent-v1 | tasks per tier: 6 | tiers: 2
Paired comparisons (exact two-sided McNemar, alpha=0.05):
  fast vs reasoning: 0 fast-only pass(es), 2 reasoning-only pass(es), p=0.500 (not significant at 0.05)
Note: with 6 paired tasks, Wilson 95% intervals are wide; exact McNemar uses only discordant pairs.
```

### Reading the Sample

The reasoning tier passes two more tasks, so its point estimate is higher, but this sample does **not** establish that it is better:

- The Wilson 95% intervals are wide and overlap: `fast` is `30.0%` to `90.3%`, `reasoning` is `61.0%` to `100.0%`.
- Only two tasks are discordant (`fast` fails where `reasoning` passes), giving an exact McNemar `p = 0.500`.
- With six paired tasks, use this as a smoke test of the pipeline. Add more tasks or repeated trials before making strong claims.

## Task Suite

[`tasks/tasks.json`](tasks/tasks.json) defines six small, well-scoped coding tasks with difficulty tags:

| Task | Category | Difficulty | Focus |
| --- | --- | --- | --- |
| `task-001` | bug fix | easy | Off-by-one loop boundary in inclusive range expansion |
| `task-002` | parser | medium | Escaped delimiters and literal backslashes |
| `task-003` | CLI | easy | Adding a `--dry-run` flag without mutating files |
| `task-004` | refactor | medium | Deduplicating validation while preserving behavior |
| `task-005` | unit test | medium | Boundary tests for capped exponential retry delays |
| `task-006` | performance | hard | Replacing a quadratic duplicate scan with a hash-based pass |

Each task includes a prompt and concrete acceptance checks. The suite is synthetic and self-contained so results can be reproduced without external services.

## Results Format

[`runs/sample_results.jsonl`](runs/sample_results.jsonl) stores one JSON object per task attempt:

```json
{
  "run_id": "run-001",
  "tier": "fast",
  "task_id": "task-001",
  "category": "bug-fix",
  "difficulty": "easy",
  "passed": true,
  "latency_s": 9.8,
  "tokens": 1180,
  "retries": 0
}
```

Required fields read by the summarizer are `tier`, `task_id`, `passed`, `latency_s`, `tokens`, and `retries`. `run_id`, `category`, and `difficulty` are optional but validated when present.

### Validation Rules

The summarizer refuses to produce misleading comparisons and exits `2` when any of these checks fail:

- Every `task_id` must exist in the task suite.
- If `category` or `difficulty` is present in a result row, it must match the suite definition for that task.
- `run_id` values must be unique when present; `tokens` and `retries` must be non-negative integers; `latency_s` must be finite and non-negative.
- Only one attempt per `(tier, task_id)` pair is allowed, so comparisons stay paired.
- Every tier must cover the exact same set of tasks; missing or extra tasks are reported with the tier and task IDs.

Rows are grouped by `tier` in first-seen order. Add more rows or tiers to compare additional harnesses; all tiers must run the same task set.

## Output Formats and Exit Codes

| Mode | Flag | Use |
| --- | --- | --- |
| ASCII table (default) | none | Terminal use; includes table, suite context, paired comparisons, and sample-size note |
| Markdown | `--markdown` | CI step summaries, pull request comments, or docs |
| JSON | `--json` | Automation; includes per-tier metrics and pairwise comparisons |

`--markdown` and `--json` are mutually exclusive. Exit code `0` means the report was produced; exit code `2` means an input, validation, or configuration error (details go to stderr).

## Testing and CI

Run the stdlib-only unit suite locally:

```bash
python3 -m unittest discover -s tests -v
```

Tests cover Wilson intervals, exact McNemar p-values, validation failures (unknown tasks, mismatched metadata, duplicate IDs, duplicate attempts, mismatched task sets), rendering, zero-pass `n/a` handling, three-tier pairwise comparisons, and CLI exit codes/formats.

The [CI workflow](.github/workflows/ci.yml) runs on every push and pull request across Ubuntu (Python 3.10 and latest 3.x), Windows, and macOS. It runs the unit tests, validates the JSON/JSONL fixtures, and smoke-checks ASCII, Markdown, and JSON output using current major versions of `actions/checkout` and `actions/setup-python`.

## Repository Layout

```text
harness-bench/
├── README.md
├── .gitattributes
├── .github/
│   └── workflows/
│       └── ci.yml              # Cross-OS test and output smoke checks
├── bench/
│   └── summarize.py            # Stdlib-only validation, statistics, and rendering
├── runs/
│   └── sample_results.jsonl    # Synthetic fast vs. reasoning paired run logs
├── tasks/
│   └── tasks.json              # Six clean-room tasks with prompts, checks, and tags
├── tests/
│   └── test_summarize.py       # Unit tests for statistics, validation, and CLI
├── LICENSE
└── .gitignore
```

## Design Principles

- **Synthetic and reproducible** — Sample results are clearly labeled synthetic; replace them with real harness logs following the same schema.
- **Equal task definitions** — Every tier must run the same task IDs with matching metadata, so comparisons measure the harness/model rather than prompt differences.
- **Uncertainty over false precision** — Pass rates carry Wilson intervals and paired tests instead of bare percentages.
- **Multiple axes, no single score** — Pass rate, latency, tokens, tokens per pass, and retries are reported separately so cost and reliability trade-offs stay explicit.
- **Zero dependencies** — Summarization, tests, and CI use only Python 3 and its standard library.
