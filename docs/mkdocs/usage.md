# Usage

goodmorning-claude provides four subcommands for managing and firing the daily ping. All commands require **macOS** — the CLI refuses to run on any other platform.

## `install` — Install the daily schedule

```bash
goodmorning-claude install [--time HH:MM ...]
```

Writes a LaunchAgent plist to `~/Library/LaunchAgents/com.waterjuice.goodmorning-claude.plist` and loads it with `launchctl bootstrap`. The schedule fires at each specified wall-clock time every day. Default is `07:05 12:10 17:15` if `--time` is omitted — three pings spaced 5h05m apart, just over the 5-hour window length, so each one lands after the previous window has closed and opens a fresh one that carries through to the next.

```bash
# Default: 07:05, 12:10 and 17:15 every day
goodmorning-claude install

# A single custom time
goodmorning-claude install --time 06:30

# Several custom times (space-separated)
goodmorning-claude install --time 07:00 13:00 18:00
```

Times are sorted and de-duplicated, so order does not matter and repeats are collapsed.

| Option         | Description                                                           |
|----------------|----------------------------------------------------------------------|
| `--time`, `-t` | One or more times in `HH:MM` (default: `07:05 12:10 17:15`)           |

Install time also resolves the absolute path to `claude` and pins it into the plist as the `GOODMORNING_CLAUDE_BIN` environment variable, which `run` prefers over a `PATH` lookup. That way the schedule keeps firing even though launchd never sources your shell init scripts — which is exactly where `claude` tends to come from (nvm, asdf, Homebrew path munging, etc.).

`install` refuses to run from an ephemeral location — a `uvx` invocation, or anything under a temp directory — because the plist records an absolute path to the executable, and a path in uv's cache can be removed by `uv cache prune`. Install goodmorning-claude persistently (`uv tool install` or `pip install`) before scheduling it.

## `uninstall` — Remove the daily schedule

```bash
goodmorning-claude uninstall
```

Unloads the LaunchAgent (`launchctl bootout`) and removes the plist. Safe to run even if nothing is installed.

## `status` — Show the current schedule

```bash
goodmorning-claude status
```

Reports whether the schedule is installed and, if so, at what times it is set to fire.

```
Installed (launchd) — fires daily at 07:05, 12:10, 17:15.
```

`status` asks launchd directly whether it has loaded the agent, rather than just checking that the plist file exists. The two can disagree — an agent that was booted out by hand is still "installed" on disk but will never fire. In that case `status` says so and exits `1`:

```
Installed (launchd) — fires daily at 07:05, 12:10, 17:15.

WARNING: the plist exists but launchd has not loaded it, so the schedule will NOT fire.
Re-run `goodmorning-claude install` to reload it.
```

This makes `status` safe to use as a health check (`goodmorning-claude status || ...`).

## `run` — Fire the ping now

```bash
goodmorning-claude run
```

Invokes `claude -p "hi"` directly with a 120-second timeout. Normally called by the scheduler; run it manually to test your setup or to open the window on demand.

When the schedule is installed, `run` prefers the absolute `claude` path that was pinned at install time (via the `GOODMORNING_CLAUDE_BIN` env var the LaunchAgent sets). When run from a normal shell it falls back to a `PATH` lookup. If `claude` cannot be found, `run` fails with a clear error.

Output:

```
Pinging Claude via /opt/homebrew/bin/claude...
Ping succeeded in 1.8s.
```

Pass `-v` to also print the chosen binary, the full argv, and Claude's stdout.

## Global Options

| Option              | Description                                                       |
|---------------------|-------------------------------------------------------------------|
| `--verbose`, `-v`   | Show detailed logs of every action and subprocess call (stderr)   |
| `--version`         | Show version and exit                                             |
| `--license`         | Show licence information and exit                                 |
| `--help`            | Show help and exit                                                |

`-v` may appear either before or after the subcommand:

```bash
goodmorning-claude -v install --time 07:05
goodmorning-claude install -v --time 07:05
```

## File Locations

| Path                                                                | Purpose            |
|---------------------------------------------------------------------|--------------------|
| `~/Library/LaunchAgents/com.waterjuice.goodmorning-claude.plist`    | LaunchAgent plist  |
| `~/Library/Logs/goodmorning-claude.log`                             | Ping stdout/stderr |
