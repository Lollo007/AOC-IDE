# AoC Studio

A small local IDE for [Advent of Code](https://adventofcode.com): puzzle text, your personal input,
a Monaco editor with live syntax checks and completion, example tests and answer submission in one window.

## Start

Double-click `start.cmd`, or run `.\start.ps1` in PowerShell. The browser opens at http://127.0.0.1:8023.

The first start creates a virtual environment in `%LOCALAPPDATA%\AocStudio\venv` (outside OneDrive)
and installs the dependencies. Options: `.\start.ps1 -Port 9000 -NoBrowser`.

## First steps

1. **⚙ Settings → Session cookie.** Log in on adventofcode.com, press F12 → Application → Cookies,
   and copy the value of `session`. It is saved in `%APPDATA%\AocStudio\config.toml`, not in this folder.
   Use *Test connection* to check it. Also fill in a contact (GitHub URL or email) for the User-Agent,
   as Advent of Code asks of automated tools.
2. Pick a day. `solutions/<year>/dayNN.py` is created from a template with `part1(data)` and `part2(data)`.
   `data` is the raw input as a string. Return the answer and the IDE shows it.
3. **Tests tab → ⇣ From puzzle** copies the example and its expected answer from the puzzle text.
   Check the guess, then press **F7**.
4. **F5 / F6** run part 1 / part 2 on your real input. Use **Submit** on the result card.
   Rejected answers are remembered and never sent twice.

| Key | Action |
|---|---|
| F5 / F6 | Run part 1 / part 2 on the puzzle input |
| F7 | Run the example tests |
| Ctrl+S | Save (also autosaves after 1 s) |
| Shift+Alt+F | Format with ruff |
| Ctrl+Space | Completion |

## aoc_utils

`from aoc_utils import *` gives you parsing helpers (`lines`, `blocks`, `ints`, `grid`, `matrix`, …),
grid helpers (`DIRS4`, `neighbors4`, `manhattan`, `print_grid`, …), `bfs`, `dijkstra`, and the usual
imports (`re`, `math`, `heapq`, `Counter`, `defaultdict`, `deque`, `cache`, …). Hover any name for its docs.
Add your own helpers there; completion and checks pick them up.

## Folders

| Folder | Contents | In git? |
|---|---|---|
| `solutions/` | your code | no |
| `tests/` | example tests per day (copied from the puzzle text) | no |
| `inputs/` | downloaded inputs (fetched once, then cached) | no: AoC asks that inputs aren't published |
| `cache/` | puzzle texts, submitted answers | no |

All four folders are created on first use. The session cookie is stored outside the project in
`%APPDATA%\AocStudio\config.toml`, so the repository only contains the IDE itself.

## Third-party packages

Solutions run with the IDE's Python. To use `numpy`, `networkx` etc.:

```powershell
& "$env:LOCALAPPDATA\AocStudio\venv\Scripts\python.exe" -m pip install numpy networkx
```

Or set another interpreter under Settings → Python interpreter.

## Adding a language

Implement `server/languages/base.py:Language` (template, run command, and optionally diagnostics,
completion, formatting) and register it in `server/languages/__init__.py`. The run command must emit the
small JSON line protocol described in `base.py`; `languages/python/harness.py` is the reference.
