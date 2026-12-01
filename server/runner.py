"""Runs a solution in a child process and turns its output into NDJSON events."""
from __future__ import annotations

import json
import os
import subprocess
import threading
import time
from collections.abc import Iterator
from pathlib import Path

MARK = "\x1eAOC:"
MAX_OUTPUT_LINES = 5000
NO_WINDOW = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0

_runs: dict[str, dict] = {}


def _line(event: dict) -> bytes:
    return (json.dumps(event) + "\n").encode("utf-8")


def stream(run_id: str, cmd: list[str], jobs: list[dict], timeout: int, cwd: Path,
           cleanup: list[Path]) -> Iterator[bytes]:
    by_id = {j["id"]: j for j in jobs}
    env = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUNBUFFERED": "1",
           "PYTHON_COLORS": "0", "NO_COLOR": "1"}  # plain tracebacks, no ANSI escapes
    try:
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                cwd=str(cwd), env=env, text=True, encoding="utf-8", errors="replace",
                                creationflags=NO_WINDOW)
    except OSError as exc:
        yield _line({"type": "fatal", "message": f"Could not start {cmd[0]}: {exc}"})
        for p in cleanup:
            p.unlink(missing_ok=True)
        return

    state = {"proc": proc, "stopped": False, "timed_out": False}
    _runs[run_id] = state

    def on_timeout():
        state["timed_out"] = True
        proc.kill()

    timer = threading.Timer(timeout, on_timeout)
    timer.daemon = True
    timer.start()
    started = time.perf_counter()
    printed = 0
    try:
        yield _line({"type": "started", "run_id": run_id, "jobs": len(jobs)})
        for raw in proc.stdout:
            idx = raw.find(MARK)
            if idx >= 0:
                if idx > 0:
                    yield _line({"type": "stdout", "text": raw[:idx] + "\n"})
                try:
                    event = json.loads(raw[idx + len(MARK):])
                except ValueError:
                    yield _line({"type": "stdout", "text": raw})
                    continue
                job = by_id.get(event.get("id"))
                if job:
                    event.update(part=job["part"], kind=job["kind"], label=job["label"])
                    expected = job.get("expected")
                    if event.get("type") == "result" and expected:
                        event["expected"] = expected
                        event["passed"] = event.get("status") == "ok" and event.get("value", "").strip() == expected
                yield _line(event)
                continue
            printed += 1
            if printed <= MAX_OUTPUT_LINES:
                yield _line({"type": "stdout", "text": raw})
            elif printed == MAX_OUTPUT_LINES + 1:
                yield _line({"type": "truncated", "message": f"Output truncated after {MAX_OUTPUT_LINES} lines."})
        code = proc.wait()
        yield _line({"type": "exit", "code": code, "ms": (time.perf_counter() - started) * 1000,
                     "stopped": state["stopped"], "timed_out": state["timed_out"], "timeout": timeout})
    finally:
        timer.cancel()
        _runs.pop(run_id, None)
        if proc.poll() is None:
            proc.kill()
        for p in cleanup:
            p.unlink(missing_ok=True)


def stop(run_id: str) -> bool:
    state = _runs.get(run_id)
    if not state:
        return False
    state["stopped"] = True
    state["proc"].kill()
    return True
