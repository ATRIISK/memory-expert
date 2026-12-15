# Changelog

## 0.1.0 · 2026-12-15

First tagged release. Existing Markdown projects can keep their files. Run `upgrade --l2 .memory --dry-run` from the skill CLI before upgrading a project kit.

- Added project synonym groups, optional SQLite FTS5 candidate filtering, a reproducible synthetic benchmark and a runnable English demo.
- Added opt-in session reminders. One local flag survives restarts without copying conversation content.
- Added version reporting and CI on Windows and Linux. Included the TRAE CN directory in skill distribution.
- Updated credential checks and redaction for common keys, private key blocks, credentialed URLs and Chinese password phrases. These checks are heuristic.
- Replaced L1 modification-time comparisons with changes against saved content digests. A checkout alone should no longer trigger a stale-document warning.
- New files no longer need `--expect new`. Existing entries still require a matching digest, available from `recall --json`. Validation now runs in the same process.
