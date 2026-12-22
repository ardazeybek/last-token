# Changelog

All notable changes to Last Token are listed here. Versions follow [Semantic Versioning](https://semver.org).

## [Unreleased]

## [1.1.0] — 2026-12-22

### Added
- Claude Opus 5.6 and Sonnet 5.6: compaction window from the first session. A new model starts from the usage profile of
  its newest older sibling until it has enough calls of its own, so later releases are covered too.
- The band shows what this chat saved in % and dollars, and the share of the weekly limit saved this week.
- `bench/thinking_probe.py`: checks that history cuts and pruning work on models with preserved thinking.

### Changed
- Models with a 1M context by default (Opus 4.7+, Sonnet 5+, Haiku 5.5+) are recognised by version. Haiku 5.5, Opus 4.8
  and Sonnet 5 were treated as 200K models and compacted only near 1M.
- Quota weights of Sonnet (2.5) and Fable (10) follow their current API price relative to Opus (5, unchanged).

### Fixed
- Claude Code 2.1.354 opens every chat with the same instruction text, so all chats shared one cold-cache state. With a second
  chat open, a long pause went unnoticed and the whole old history was written to the cache again (215K tokens in one real
  chat). Each session now has its own state.
- A window set with `/autocompact` is yours: daily tuning keeps it. `ctx.py tune --reset` returns to automatic.
- `tune` measured the size after a compaction on the first call only. Tool, skill and agent lists (~40K in the desktop app)
  return with the second call, so windows were too small and long chats compacted too often.
- Cold digest and automatic fresh start: the shortened history was lost on the next request, which sent the whole old
  history again (a cache marker that moves between requests changed the prompt's fingerprint).
- Global mode: the SessionStart memory block stays under Claude Code's 10,000-char hook limit. Above it, only a 2 KB
  preview reached the model, so rules, decisions and the archive index were lost. Index lines now name only the file
  (the archive folder is given once), and the oldest lines are dropped first if the block is still too long.

## [1.0.0] — 2026-12-03

First stable release.

### Added
- Deterministic compaction: older details are archived to disk, not lost, with no extra model calls.
- Cold-cache pruning of old tool outputs and look-up subagents on Haiku.
- Live plan-quota pane and a status band that says when a fresh chat is cheaper.
- Automatic fresh start for long chats (`autoNewChat`).
- Code map commands (`show`, `where`, `uses`, `outline`, `map`) that are cheaper than reading files.
- One-line installer (`get.sh`) and `self-update`.
