# CLAUDE.md

This file provides guidance for AI agents working on this project.

## Project Overview

goodmorning-claude is a tiny macOS scheduler that pings the `claude` CLI each morning at a user-chosen time. Its only purpose is to open Claude's 5-hour usage window at a predictable wall-clock hour — it runs `claude -p "hi"` and exits. Scheduling is delegated to launchd via a LaunchAgent plist.

**This is a macOS-only project.** Do not add systemd, cron, or any other platform support. The CLI refuses to run on non-Darwin platforms.

## Language and Spelling

Use **Australian English** throughout:
- colour (not color)
- initialise (not initialize)
- sanitise (not sanitize)
- organisation (not organization)

## Code Style

### Python Files

Every Python file should have:
1. A file header block with description and version history
2. Section headers separating major sections (Imports, Constants, Functions, etc.)
3. Horizontal separators (92 chars of `-`) above each function definition

Example structure:
```python
# ----------------------------------------------------------------------------------------
#   filename.py
#   -----------
#
#   Brief description of what this module does.
#
#   (c) 2026 WaterJuice — Released under the Unlicense; see LICENSE.
#
#   Version History
#   ---------------
#   Apr 2026 - Created
# ----------------------------------------------------------------------------------------
```

### General

- Python 3.12+ (do **not** use `from __future__ import annotations`)
- Use type hints throughout
- Prefer pathlib.Path over os.path
- Single-line imports, no blank lines between import groups (configured in pyproject.toml)
- Run `make format` to auto-fix import ordering
- Zero external dependencies — stdlib only

## Common Commands

```bash
make help       # Show all available targets
make check      # Run ruff + pyright
make format     # Auto-fix and format code
make build      # Build wheel + docs into output/
make docs       # Build HTML documentation into html/
make clean      # Remove build artefacts
make dev        # Just create dev (.venv) setup
```

## Project Structure

```
goodmorning_claude/
├-- __init__.py         # Package init, exports __version__
├-- __main__.py         # Entry point for python -m goodmorning_claude
├-- version.py          # Version string handling
├-- log.py              # set_verbose / vlog helpers for --verbose mode
├-- cli.py              # CLI commands and argument parsing
└-- scheduler.py        # launchd plist install/uninstall/status
```

## Architecture

### The Ping
- `run` invokes `claude -p "hi"` via subprocess with a 120s timeout
- Output is captured; stderr is surfaced on non-zero exit
- `run` calls `scheduler.trim_log()` first: launchd appends to the log forever and
  nothing else rotates it, so it is rolled to a single `.1` sibling past 1 MB

### launchd Scheduler
- Plist written to `~/Library/LaunchAgents/com.waterjuice.goodmorning-claude.plist`
- Uses `StartCalendarInterval` with `Hour` / `Minute` keys for wall-clock firing
- Loaded with `launchctl bootstrap gui/<uid>`, unloaded with `launchctl bootout`
- Stdout/stderr captured to `~/Library/Logs/goodmorning-claude.log`
- The `claude` binary is resolved at install time and pinned into the plist as the
  `GOODMORNING_CLAUDE_BIN` env var, which `run` prefers over a `PATH` lookup. (The
  plist's `PATH` is just a copy of the install-time `PATH`; nothing is prepended to it.)
  This is what makes the agent work despite launchd never sourcing shell init scripts.
- **The pin is deliberately not `resolve()`d.** `claude` is normally a stable symlink
  into a versioned directory (`~/.local/bin/claude -> .../versions/2.1.110`) that Claude
  Code retargets on every self-update. Pinning the resolved target would freeze the
  schedule on one version, and break it outright once that version is pruned. `run` also
  falls back to a `PATH` lookup if the pin no longer exists, so an old plist self-heals.

### Invariants Worth Preserving
These exist because the tool is meant to be forgotten about — a schedule that silently
stops firing is the failure mode that matters, so the code refuses to create states it
cannot report honestly:
- **A plist on disk means launchd accepted it.** If `launchctl bootstrap` fails,
  `install` deletes the plist it just wrote rather than leaving a file that `status`
  would report as a working schedule.
- **`status` asks launchd, it does not just stat the file.** `Status` carries both
  `installed` (plist readable) and `loaded` (`launchctl print` succeeds); when they
  disagree, `status` warns and exits 1.
- **`status` also stats the paths the plist records.** launchd registers a job by
  absolute path and only discovers the path is dead when it tries to spawn it, so a job
  whose executable was deleted still reports as *loaded* and fails silently at every
  fire. `loaded` alone cannot see this; `program_exists` / `claude_bin_exists` can.
- **`install` refuses to run from an ephemeral path.** The plist bakes in an absolute
  path to this executable, so installing from a `uvx` run (uv's prunable cache) or a
  temp dir would produce a schedule that works until the directory is cleaned up. See
  `_ephemeral_reason`.
- **`uninstall` boots out unconditionally**, even with no plist on disk — the agent can
  still be loaded after the file was deleted by hand.

### Platform Check
- `cli.py` asserts `sys.platform == "darwin"` before dispatching any subcommand
- `--help`, `--version`, and `--license` work on any platform (for CI builds on Linux)

### Verbose Logging
- `--verbose` / `-v` is a shared flag accepted both before and after the subcommand
  (implemented via an argparse parent parser)
- `log.set_verbose(bool)` is called once after parsing; `log.vlog(msg)` then emits
  prefixed messages to stderr at strategic points in `cli.py` and `scheduler.py`

## Versioning

- Version is derived from git tags via uv-dynamic-versioning
- Create a tag like `0.1.0` before running `make build` for a release (no `v` prefix)
- The build generates `_version.py` at build time, which is not committed
- If no tags exist, version falls back to "dev"

## Commits

When committing:
- Use clear, descriptive commit messages
- Include `Co-Authored-By: Claude Opus 4.6 <noreply@anthropic.com>` in commits made with AI assistance
- **Never rewrite git history** unless explicitly asked to

## Licence

Released under the [Unlicense](https://unlicense.org/) — public domain.
