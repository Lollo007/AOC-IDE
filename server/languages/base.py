"""The interface every language plugin implements.

To add a language: subclass Language, implement at least `template` and `run_command`, and
register an instance in languages/__init__.py. Editor features (diagnostics, completion,
hover, signatures, formatting) are optional - the defaults simply return nothing.

`run_command` must start a process that reads the jobs file (a JSON list of
{"id", "part", "input"}) and prints one protocol line per event:
    "\\x1eAOC:" + JSON   with   {"type": "result", "id": ..., "status": "ok", "value": ..., "ms": ...}
(see python/harness.py for the full set of events). Everything else it prints is shown as output.
"""
from __future__ import annotations

from pathlib import Path

from ..storage import SOLUTIONS


class LanguageError(Exception):
    """A user-facing error from a language tool (e.g. the formatter rejected the code)."""


class Language:
    id: str = ""
    name: str = ""
    extension: str = ""
    monaco: str = ""  # Monaco language id used for highlighting

    def info(self) -> dict:
        return {"id": self.id, "name": self.name, "extension": self.extension, "monaco": self.monaco}

    def solution_path(self, year: int, day: int) -> Path:
        return SOLUTIONS / str(year) / f"day{day:02d}{self.extension}"

    def template(self, year: int, day: int, title: str) -> str:
        raise NotImplementedError

    def run_command(self, solution_path: Path, jobs_path: Path) -> list[str]:
        raise NotImplementedError

    # optional editor features ----------------------------------------------------------
    def diagnostics(self, code: str, path: str | None) -> list[dict]:
        """[{line, column, end_line, end_column, severity: error|warning|info, message, source}]"""
        return []

    def complete(self, code: str, path: str | None, line: int, column: int) -> list[dict]:
        """[{name, type, description}] - line is 1-based, column 0-based."""
        return []

    def hover(self, code: str, path: str | None, line: int, column: int) -> str | None:
        """Markdown or None."""
        return None

    def signature(self, code: str, path: str | None, line: int, column: int) -> dict | None:
        """{label, doc, params: [{label: [start, end]}], active} or None."""
        return None

    def format(self, code: str, path: str | None) -> str:
        raise LanguageError(f"No formatter for {self.name}.")
