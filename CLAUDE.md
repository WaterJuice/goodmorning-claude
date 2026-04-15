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

### launchd Scheduler
- Plist written to `~/Library/LaunchAgents/com.waterjuice.goodmorning-claude.plist`
- Uses `StartCalendarInterval` with `Hour` / `Minute` keys for wall-clock firing
- Loaded with `launchctl bootstrap gui/<uid>`, unloaded with `launchctl bootout`
- Stdout/stderr captured to `~/Library/Logs/goodmorning-claude.log`
- PATH env var is resolved at install time (prepending `claude`'s directory) so the
  agent works regardless of the user's shell init scripts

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
