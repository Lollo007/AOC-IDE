"""File locations inside the project and small JSON stores."""
from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "web"
SOLUTIONS = ROOT / "solutions"
INPUTS = ROOT / "inputs"
TESTS = ROOT / "tests"
CACHE = ROOT / "cache"
RUNS = CACHE / "runs"
ANSWERS_PATH = CACHE / "answers.json"

_lock = threading.RLock()


def read_json(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return default


def write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    for attempt in range(5):  # OneDrive / virus scanners can briefly lock files on Windows
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            if attempt == 4:
                raise
            time.sleep(0.1)


def write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="")


def input_path(year: int, day: int) -> Path:
    return INPUTS / str(year) / f"day{day:02d}.txt"


def puzzle_path(year: int, day: int) -> Path:
    return CACHE / "puzzles" / str(year) / f"day{day:02d}.json"


def tests_path(year: int, day: int) -> Path:
    return TESTS / str(year) / f"day{day:02d}.json"


def load_tests(year: int, day: int) -> list[dict]:
    return read_json(tests_path(year, day), [])


def save_tests(year: int, day: int, tests: list[dict]) -> None:
    write_json(tests_path(year, day), tests)


# --- answers: what was accepted / rejected, so wrong answers are never sent twice ---

def get_answers(year: int, day: int) -> dict:
    with _lock:
        data = read_json(ANSWERS_PATH, {})
    return data.get(str(year), {}).get(str(day), {})


def record_answer(year: int, day: int, part: int, answer: str, correct: bool, hint: str | None = None) -> None:
    with _lock:
        data = read_json(ANSWERS_PATH, {})
        entry = (data.setdefault(str(year), {})
                     .setdefault(str(day), {})
                     .setdefault(str(part), {"correct": None, "wrong": []}))
        if correct:
            if entry.get("correct") == answer:
                return
            entry["correct"] = answer
        else:
            if any(w["answer"] == answer for w in entry["wrong"]):
                return
            entry["wrong"].append({"answer": answer, "hint": hint})
        write_json(ANSWERS_PATH, data)


def local_stars(year: int) -> dict[int, int]:
    with _lock:
        data = read_json(ANSWERS_PATH, {}).get(str(year), {})
    return {int(day): sum(1 for p in parts.values() if p.get("correct")) for day, parts in data.items()}
