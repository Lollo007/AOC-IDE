"""Python support: template, compile + pyflakes diagnostics, Jedi completion, ruff formatting."""
from __future__ import annotations

import ast
import importlib
import os
import subprocess
import sys
import threading
import warnings
from pathlib import Path

import jedi
from pyflakes import checker as pyflakes_checker
from pyflakes import messages as pyflakes_messages

from ... import config
from ...storage import ROOT
from ..base import Language, LanguageError

HARNESS = Path(__file__).with_name("harness.py")
NO_WINDOW = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0

_ERROR_NAMES = ("UndefinedName", "UndefinedLocal", "UndefinedExport", "DuplicateArgument",
                "ReturnOutsideFunction", "YieldOutsideFunction", "ContinueOutsideLoop",
                "BreakOutsideLoop", "DefaultExceptNotLast", "TwoStarredExpressions")
ERROR_MESSAGES = tuple(getattr(pyflakes_messages, n) for n in _ERROR_NAMES if hasattr(pyflakes_messages, n))

TEMPLATE = '''"""Advent of Code @YEAR@ - @TITLE@
@URL@
"""
from aoc_utils import *


def parse(data: str):
    return lines(data)


def part1(data: str):
    rows = parse(data)
    print(len(rows), "rows")
    return None


def part2(data: str):
    return None
'''


# --- star-import resolution, so `from aoc_utils import *` does not drown the file in warnings --

def _public_names(tree: ast.Module) -> set[str]:
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "__all__" for t in node.targets):
            if isinstance(node.value, (ast.List, ast.Tuple)):
                return {e.value for e in node.value.elts if isinstance(e, ast.Constant) and isinstance(e.value, str)}
    names: set[str] = set()
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.add(node.name)
        elif isinstance(node, (ast.Assign, ast.AnnAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            names.update(t.id for t in targets if isinstance(t, ast.Name))
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            names.update((a.asname or a.name).split(".")[0] for a in node.names if a.name != "*")
    return {n for n in names if not n.startswith("_")}


_star_cache: dict[tuple, set[str] | None] = {}


def _star_names(module: str, solution_dir: Path | None) -> set[str] | None:
    """Names a star import of `module` provides, or None if the module can't be resolved."""
    for base in filter(None, (solution_dir, ROOT)):
        local = base / (module.replace(".", "/") + ".py")
        if local.exists():
            key = (str(local), local.stat().st_mtime)
            if key not in _star_cache:
                try:
                    _star_cache[key] = _public_names(ast.parse(local.read_text(encoding="utf-8")))
                except (SyntaxError, OSError, ValueError):
                    _star_cache[key] = None
            return _star_cache[key]
    key = (module,)
    if key not in _star_cache:
        try:
            mod = importlib.import_module(module)
            names = getattr(mod, "__all__", None) or [n for n in dir(mod) if not n.startswith("_")]
            _star_cache[key] = set(names)
        except Exception:
            _star_cache[key] = None
    return _star_cache[key]


def _word_end(lines: list[str], line: int, col0: int) -> int:
    """1-based end column of the identifier starting at 0-based col0."""
    if 1 <= line <= len(lines):
        text = lines[line - 1]
        i = col0
        while i < len(text) and (text[i].isalnum() or text[i] == "_"):
            i += 1
        if i > col0:
            return i + 1
    return col0 + 2


def _clamp(code: str, line: int, column: int) -> tuple[int, int]:
    lines = code.split("\n")
    line = min(max(line, 1), len(lines))
    column = min(max(column, 0), len(lines[line - 1].rstrip("\r")))
    return line, column


class PythonLanguage(Language):
    id = "python"
    name = "Python"
    extension = ".py"
    monaco = "python"

    def __init__(self) -> None:
        self._lock = threading.Lock()  # Jedi is not thread-safe
        self._project = jedi.Project(path=str(ROOT), added_sys_path=[str(ROOT)])
        self._env_key: str | None = None
        self._env = None

    # templates & running ---------------------------------------------------------------
    def template(self, year: int, day: int, title: str) -> str:
        return (TEMPLATE.replace("@YEAR@", str(year)).replace("@TITLE@", title)
                .replace("@URL@", f"https://adventofcode.com/{year}/day/{day}"))

    def interpreter(self) -> str:
        return config.load().python_path or sys.executable

    def run_command(self, solution_path: Path, jobs_path: Path) -> list[str]:
        return [self.interpreter(), "-u", "-B", "-X", "utf8", str(HARNESS), str(solution_path), str(jobs_path), str(ROOT)]

    # diagnostics -----------------------------------------------------------------------
    def diagnostics(self, code: str, path: str | None) -> list[dict]:
        filename = path or "<solution>"
        out: list[dict] = []
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            try:
                tree = compile(code, filename, "exec", ast.PyCF_ONLY_AST)
            except SyntaxError as e:
                line = e.lineno or 1
                col = e.offset or 1
                end_line = getattr(e, "end_lineno", None) or line
                end_col = getattr(e, "end_offset", None) or col + 1
                if end_line < line or (end_line == line and end_col <= col):
                    end_line, end_col = line, col + 1
                out.append({"line": line, "column": col, "end_line": end_line, "end_column": end_col,
                            "severity": "error", "message": f"SyntaxError: {e.msg}", "source": "python"})
                return out
        lines = code.split("\n")
        for w in caught:
            if issubclass(w.category, SyntaxWarning):
                out.append({"line": w.lineno or 1, "column": 1, "end_line": w.lineno or 1, "end_column": 200,
                            "severity": "warning", "message": str(w.message), "source": "python"})

        solution_dir = Path(path).parent if path else None
        checker = pyflakes_checker.Checker(tree, filename=filename)
        for m in sorted(checker.messages, key=lambda m: (m.lineno, m.col)):
            message = m.message % m.message_args
            severity = "error" if isinstance(m, ERROR_MESSAGES) else "warning"
            if isinstance(m, pyflakes_messages.ImportStarUsed):
                if _star_names(m.message_args[0], solution_dir) is not None:
                    continue
                severity = "info"
            elif isinstance(m, pyflakes_messages.ImportStarUsage):
                name, modules = m.message_args
                resolved = [_star_names(mod.strip(), solution_dir) for mod in modules.split(",")]
                if any(names is not None and name in names for names in resolved):
                    continue
                if all(names is not None for names in resolved):
                    message, severity = f"undefined name '{name}'", "error"
                else:
                    severity = "info"
            elif isinstance(m, pyflakes_messages.UnusedImport) and str(m.message_args[0]).endswith(".*"):
                severity = "info"
            out.append({"line": m.lineno, "column": m.col + 1, "end_line": m.lineno,
                        "end_column": _word_end(lines, m.lineno, m.col),
                        "severity": severity, "message": message, "source": "pyflakes"})
        return out

    # jedi --------------------------------------------------------------------------------
    def _environment(self):
        python_path = config.load().python_path
        if not python_path:
            return None
        if python_path != self._env_key:
            self._env_key = python_path
            try:
                self._env = jedi.create_environment(python_path, safe=False)
            except Exception:
                self._env = None
        return self._env

    def _script(self, code: str, path: str | None) -> jedi.Script:
        return jedi.Script(code=code, path=path, project=self._project, environment=self._environment())

    def complete(self, code, path, line, column):
        line, column = _clamp(code, line, column)
        with self._lock:
            completions = self._script(code, path).complete(line, column)
            return [{"name": c.name, "type": c.type, "description": c.description} for c in completions[:300]]

    def hover(self, code, path, line, column):
        line, column = _clamp(code, line, column)
        with self._lock:
            script = self._script(code, path)
            names = script.help(line, column)
            if not names:
                return None
            n = names[0]
            if n.type == "keyword":
                return None
            sigs = n.get_signatures()
            if sigs:
                header = sigs[0].to_string()
            elif n.type in ("statement", "param", "instance"):
                types = sorted({i.name for i in script.infer(line, column)})
                header = f"{n.name}: {' | '.join(types)}" if types else n.description
            else:
                header = n.description
            doc = n.docstring(raw=True)
        parts = [f"```python\n{header}\n```"]
        if doc:
            parts.append(doc[:3000])
        return "\n\n".join(parts)

    def signature(self, code, path, line, column):
        line, column = _clamp(code, line, column)
        with self._lock:
            sigs = self._script(code, path).get_signatures(line, column)
            if not sigs:
                return None
            sig = sigs[0]
            label = sig.to_string()
            params = []
            pos = label.find("(") + 1
            for p in sig.params:
                text = p.to_string()
                idx = label.find(text, pos)
                if idx < 0:
                    params.append({"label": [pos, pos]})
                    continue
                params.append({"label": [idx, idx + len(text)]})
                pos = idx + len(text)
            return {"label": label, "doc": sig.docstring(raw=True)[:2000], "params": params, "active": sig.index}

    # formatting ----------------------------------------------------------------------------
    def format(self, code, path):
        cmd = [sys.executable, "-m", "ruff", "format", "--stdin-filename", path or "solution.py", "-"]
        try:
            r = subprocess.run(cmd, input=code, capture_output=True, text=True, encoding="utf-8",
                               timeout=20, creationflags=NO_WINDOW, cwd=str(ROOT))
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise LanguageError(f"Could not run ruff: {exc}") from exc
        if r.returncode != 0:
            raise LanguageError(r.stderr.strip() or "ruff could not format the file.")
        return r.stdout
