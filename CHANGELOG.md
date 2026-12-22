# Changelog

## v0.1.0-beta

First tagged release.

- Compares coding agents on a fixed task suite: pass rate, time, tokens, and retries.
- Pass rates carry Wilson 95% confidence intervals.
- Tiers are compared pairwise with an exact McNemar test on the tasks where they disagree.
- Result logs are validated against the suite, and every tier must cover the same tasks.
- Text, JSON, and Markdown reports.
