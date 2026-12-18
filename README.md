[![CI](https://github.com/notrlck/harness-bench/actions/workflows/ci.yml/badge.svg)](https://github.com/notrlck/harness-bench/actions/workflows/ci.yml)

# harness-bench

A small, clean-room benchmark harness for comparing coding agents side by side with objective numbers instead of anecdotes. It defines a compact suite of deterministic coding tasks and summarizes run logs into a comparison table across model tiers or harnesses.

## What It Measures

| Metric | Definition | Why it matters |
| --- | --- | --- |
| Pass rate | Passed task attempts divided by total attempts in the tier | Primary quality signal; never trade this away silently |
| Average latency | Mean wall-clock seconds per task attempt | Reveals the speed cost of deeper reasoning or extra tool use |
| Average tokens | Mean token usage per task attempt | Connects quality and time to cost and context pressure |
| Retries per task | Mean recorded retry count per task attempt | Captures flakiness and the operational cost of recovering from failures |

A faster tier is not automatically better if its pass rate drops, and a reasoning tier is not automatically better if its latency and token cost explode. This repository keeps those trade-offs visible in one table.

## Quick Start

Summarize the bundled synthetic sample runs as an ASCII table:

```bash
python3 bench/summarize.py
```

Print a Markdown table instead:

```bash
python3 bench/summarize.py --markdown
```

Summarize a different JSONL results file:

```bash
python3 bench/summarize.py --input path/to/results.jsonl --markdown
```

The bundled [sample results](runs/sample_results.jsonl) are synthetic and compare a `fast` tier against a `reasoning` tier:

```text
+-----------+--------+-----------+-----------------+------------+----------------+
| Tier      | Passed | Pass Rate | Avg Latency (s) | Avg Tokens | Retries / Task |
+-----------+--------+-----------+-----------------+------------+----------------+
| fast      | 4/6    | 66.7%     | 14.8            | 1903       | 0.50           |
| reasoning | 6/6    | 100.0%    | 38.8            | 6175       | 0.17           |
+-----------+--------+-----------+-----------------+------------+----------------+
```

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
  "difficulty": "easy",
  "passed": true,
  "latency_s": 9.8,
  "tokens": 1180,
  "retries": 0
}
```

Required fields read by the summarizer are `tier`, `task_id`, `passed`, `latency_s`, `tokens`, and `retries`. Extra fields such as `run_id`, `difficulty`, or harness metadata are preserved in the log but ignored by the summary. Rows are grouped by `tier` in first-seen order; add more rows or tiers to compare additional harnesses.

## Repository Layout

```text
harness-bench/
├── README.md
├── .github/
│   └── workflows/
│       └── ci.yml              # Runs the Markdown summary on push and pull request
├── bench/
│   └── summarize.py            # Stdlib-only comparison table generator
├── runs/
│   └── sample_results.jsonl    # Synthetic fast vs. reasoning tier run logs
├── tasks/
│   └── tasks.json              # Six clean-room tasks with prompts, checks, and tags
├── LICENSE
└── .gitignore
```

## Design Principles

- **Synthetic and reproducible** — Sample results are clearly labeled synthetic; replace them with real harness logs that follow the same schema.
- **Equal task definitions** — Every tier runs the same task definitions and acceptance checks, so comparisons measure the harness/model rather than prompt differences.
- **Multiple axes, no single score** — Pass rate, latency, tokens, and retries are reported separately so cost and reliability trade-offs stay explicit.
- **Zero dependencies** — Summarization and CI use only Python 3 and its standard library.
