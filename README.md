# arvre

A terminal graph of your Claude Code sessions and their forks.

`arvre` shows your Claude Code sessions and their forks as a tree. Navigate through them, resume sessions, see which session was forked from which,  and jump between parents and children.

Example output (sample names, flowchart style):

```
                                  ┌──────────────────────────┐
                               ┌──│ Spike rename test        │
┌──────────────────────────┐   │  │ 1m ago · no children     │
│ Auth refactor            │───┤  └──────────────────────────┘
│ 3h ago · 2 children      │   │
└──────────────────────────┘   │  ┌──────────────────────────┐      ┌──────────────────────────┐
                               └──│ Try the other approach   │──────│ Fix token refresh        │
                                  │ 1h ago · 1 child         │      │ 30m ago · no children    │
                                  └──────────────────────────┘      └──────────────────────────┘
```

## Install

With pipx (macOS and Linux, Python 3.11+):

```sh
pipx install arvre
```

You need Claude Code installed, with `claude` on your `PATH`, for the "open in this terminal" action.

## Usage

```sh
arvre                      # last 24h, every project, as a flowchart
arvre --this-dir           # only sessions from the current directory
arvre --all-time           # every session, not only the last 24 hours
arvre --style compact      # start with the compact tree instead
arvre --style flow-sm      # start with a narrower, top-down flowchart instead
arvre --theme ocean        # start with a colour theme
arvre --show-archived      # start with archived sessions visible too
arvre --claude-dir ~/.claudeultra  # read sessions from another Claude config directory
arvre --open-in window     # inside tmux: open / fork / new start in a new tmux window (or: pane)
arvre --print              # print the tree as text and exit
```

Run `arvre --help` for all options.

### Keys

| Key | Action |
| --- | --- |
| `↑` / `↓` (`k` / `j`) | Move. In compact style and flow-sm, through the tree. In the flow (left-to-right) flowchart, to the next session at the same depth. |
| `←` / `→` (`h` / `l`) | Go to the parent / first child |
| `Enter` | Open the action menu for the selected session (or click it twice) |
| `/` | Search: filter the graph as you type (see [Search](#search)) |
| `f` | Fork the selected session |
| `n` | Start a new session in the selected session's directory |
| `x` | Archive / unarchive the selected session (hides it from the graph; never touches the session file itself) |
| `z` | Toggle whether archived sessions are shown |
| `a` | Toggle last 24 hours / all time |
| `p` | Toggle this directory / all projects |
| `v` | Cycle style: `compact`, `flow`, `flow-sm` (a narrower, top-down flowchart: each fork indented under its parent, which suits tall, narrow screens or deep fork chains) |
| `t` | Cycle colour themes (`classic`, `ocean`, `forest`, `sunset`) |
| `o` | Inside tmux: cycle where sessions open (this terminal, a new tmux window, a new tmux pane); remembered between runs |
| `r` | Reload |
| `q` / `Esc` | Quit (with a search open, `Esc` clears the search first) |

The action menu offers the same actions as the keys above, plus:

- **Open in this terminal**: runs `claude --resume <id>` in the session's directory, and returns to arvre when Claude exits.
- **Copy command**: copies `cd '<dir>' && claude --resume <id>` to the clipboard, for pasting into another terminal.

### Search

Press `/` and type: the graph narrows to the sessions that match, plus the rest of each match's family tree. Every word you type has to be found in a session, in either of two places:

- its **title, folder or branch**, loosely. A word matches as a fragment (`efac` finds "Auth refactor") or as an abbreviation built from the starts of words (`authref`, `ar`).
- its **messages**: what you typed and what Claude replied, matched as written (ignoring case). Tool calls, tool output and thinking are not searched.

A fork starts as a copy of its parent's messages, so text from before the fork is found in both.

`Enter` leaves the search box with the filter still on, so the other keys work on what's left. `Esc` clears the search. The search only looks inside the other filters (`a`, `p`, `z`); the search bar says how many more sessions match outside them.

### Running sessions

Sessions with a live `claude` process are marked `▶ … · running`, and the detail line says where (a tmux pane, or a pid) and whether Claude is idle or busy. The marks update every few seconds. **Open** on a running session never starts a second copy, because two Claude processes writing to one session would interleave its history. If the session is in a tmux pane arvre can reach, Open switches to that pane. Otherwise arvre tells you it is already open elsewhere. Fork and New are unaffected.

arvre finds running sessions in the per-process records Claude Code writes to `<claude dir>/sessions/<pid>.json`. It reads only those `*.json` records, never the `*.key` files beside them. Like the session files, this format is undocumented and could change.

### tmux

When arvre runs inside tmux, Open, Fork and New can start Claude in a new tmux window (named after the session) or in a new pane split beside arvre, instead of taking over arvre's terminal. arvre stays open meanwhile. A forked or new session is selected automatically once it has messages, unless you have moved the selection in the meantime.

Press `o` to cycle the target. arvre remembers the choice for next time. `--open-in here|window|pane` (or `ARVRE_OPEN_IN`) overrides the remembered choice. Outside tmux, sessions always open in this terminal.

## How forks are detected

Claude Code doesn't record a parent link when you fork a session. A fork is a copy of its parent's messages, so arvre links each session to the earlier session that shares the most message IDs with it. The details, including the verified behavior of `f` (fork) and `n` (new session), are in [docs/forks.md](docs/forks.md) and [docs/plan-0.3.md](docs/plan-0.3.md).

Session data is read from `~/.claude/projects` by default. To use another Claude Code config directory (for example if you set `CLAUDE_CONFIG_DIR`), pass `--claude-dir PATH` or set `ARVRE_CLAUDE_DIR`; arvre also honours `$CLAUDE_CONFIG_DIR`. Precedence: flag, `ARVRE_CLAUDE_DIR`, `CLAUDE_CONFIG_DIR`, `~/.claude`. When it isn't the default, the `claude` processes arvre launches (and the copied command) get the same `CLAUDE_CONFIG_DIR`, so resume and fork find the same sessions. This is an undocumented format, so a future Claude Code release could change it.

## Performance

A cold start parses every session file once; a warm start (most runs) skips any file whose size and modified time haven't changed since the last scan, via a cache at `~/.cache/arvre/` (override with `$XDG_CACHE_HOME`, or skip it entirely with `--no-cache`). On a 300-session / 650 MB corpus this took a cold scan from ~3s to a warm one of ~30ms. If a scan is slow, arvre prints an animated `building your arvre...` to the terminal instead of a blank screen.

The same scan keeps each session's message text for search in a second file there. That text is a small fraction of the session files, since most of their bulk is tool output, and it is only read the first time you search, so it doesn't slow startup. The first run after upgrading to a version with search rescans everything once to build it.

The cache is purely disposable: deleting `~/.cache/arvre/` just costs one slow rescan, never any data loss.

## Archiving

Archiving a session (`x`) hides it from the graph without touching the session file in `~/.claude`. Its forks stay visible and reconnect to the nearest ancestor still shown. The flag lives separately, at `~/.local/share/arvre/state.json` (override with `$XDG_DATA_HOME`), since losing it would be more annoying than losing the cache. There's no way to delete a session from arvre -- only to hide it.

## Development

```sh
python3 -m venv .venv
.venv/bin/pip install -e ".[test]"
.venv/bin/python -m pytest
```

## License

MIT. See [LICENSE](LICENSE).
