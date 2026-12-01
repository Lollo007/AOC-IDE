"""Runs part1/part2 of a solution file for a list of jobs.

Usage: python harness.py <solution.py> <jobs.json> <project root>

Protocol: every line starting with "\\x1eAOC:" is a JSON event for the IDE; all other output is
the solution's own printing.
"""
import importlib.util
import json
import os
import sys
import threading
import time
import traceback

MARK = "\x1eAOC:"
_out = sys.stdout
HERE = os.path.normcase(os.path.abspath(__file__))


def emit(**event):
    try:
        sys.stdout.flush()
    except Exception:
        pass
    _out.write(MARK + json.dumps(event, default=str) + "\n")
    _out.flush()


def describe(exc, solution):
    """Traceback text without harness frames, and the last line number inside the solution."""
    tb = traceback.TracebackException.from_exception(exc)
    tb.stack = traceback.StackSummary.from_list(
        [f for f in tb.stack if os.path.normcase(os.path.abspath(f.filename)) != HERE])
    line = None
    for frame in tb.stack:
        if os.path.normcase(os.path.abspath(frame.filename)) == solution:
            line = frame.lineno
    if isinstance(exc, SyntaxError) and exc.filename and \
            os.path.normcase(os.path.abspath(exc.filename)) == solution:
        line = exc.lineno
    return "".join(tb.format()), line, f"{type(exc).__name__}: {exc}"


def main():
    solution_file = os.path.abspath(sys.argv[1])
    solution = os.path.normcase(solution_file)
    with open(sys.argv[2], encoding="utf-8") as f:
        jobs = json.load(f)
    for path in (sys.argv[3], os.path.dirname(solution_file)):
        if path not in sys.path:
            sys.path.insert(0, path)
    sys.argv = [solution_file]

    try:
        spec = importlib.util.spec_from_file_location("solution", solution_file)
        module = importlib.util.module_from_spec(spec)
        sys.modules["solution"] = module
        spec.loader.exec_module(module)
    except (Exception, SystemExit) as exc:
        text, line, message = describe(exc, solution)
        emit(type="load_error", traceback=text, line=line, message=message)
        return

    for job in jobs:
        name = f"part{job['part']}"
        func = getattr(module, name, None)
        emit(type="job_start", id=job["id"])
        if not callable(func):
            emit(type="result", id=job["id"], status="missing", message=f"{name}() is not defined")
            continue
        start = time.perf_counter()
        try:
            value = func(job["input"])
        except (Exception, SystemExit) as exc:
            ms = (time.perf_counter() - start) * 1000
            text, line, message = describe(exc, solution)
            emit(type="result", id=job["id"], status="error", ms=ms, traceback=text, line=line, message=message)
            continue
        ms = (time.perf_counter() - start) * 1000
        if value is None:
            emit(type="result", id=job["id"], status="none", ms=ms)
        else:
            emit(type="result", id=job["id"], status="ok", value=str(value), ms=ms)


if __name__ == "__main__":
    # Deep recursion is common in AoC: raise the limit and run on a thread with a big stack.
    sys.setrecursionlimit(200_000)
    for megabytes in (256, 128, 64):
        try:
            threading.stack_size(megabytes * 1024 * 1024)
            break
        except (ValueError, RuntimeError):
            continue
    worker = threading.Thread(target=main)
    worker.start()
    worker.join()
