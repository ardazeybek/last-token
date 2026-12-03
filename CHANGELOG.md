# Changelog

All notable changes to Last Token are listed here. Versions follow [Semantic Versioning](https://semver.org).

## [1.0.0] — 2026-12-03

First stable release.

### Added
- Deterministic compaction: older details are archived to disk, not lost, with no extra model calls.
- Cold-cache pruning of old tool outputs and look-up subagents on Haiku.
- Live plan-quota pane and a status band that says when a fresh chat is cheaper.
- Automatic fresh start for long chats (`autoNewChat`).
- Code map commands (`show`, `where`, `uses`, `outline`, `map`) that are cheaper than reading files.
- One-line installer (`get.sh`) and `self-update`.
