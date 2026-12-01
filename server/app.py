"""HTTP API and static file server for the IDE."""
from __future__ import annotations

import shutil
import uuid
from typing import Literal

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import VERSION, config, runner, storage
from .aoc_client import AocClient, AocError, available_years, current_year, validate_day
from .languages import LANGUAGES, Language, LanguageError

app = FastAPI(title="AoC Studio", version=VERSION)
client = AocClient()
shutil.rmtree(storage.RUNS, ignore_errors=True)


@app.middleware("http")
async def _no_stale_assets(request: Request, call_next):
    response = await call_next(request)
    if request.url.path.startswith("/static/"):
        response.headers["Cache-Control"] = "no-cache"  # revalidate, so edits show up on reload
    return response


@app.exception_handler(AocError)
async def _aoc_error(_: Request, exc: AocError):
    return JSONResponse({"error": exc.message}, status_code=exc.status)


@app.exception_handler(LanguageError)
async def _language_error(_: Request, exc: LanguageError):
    return JSONResponse({"error": str(exc)}, status_code=400)


def language(lang_id: str) -> Language:
    if lang_id not in LANGUAGES:
        raise AocError(f"Unknown language '{lang_id}'", 404)
    return LANGUAGES[lang_id]


# --- static -----------------------------------------------------------------------------

@app.get("/", include_in_schema=False)
def index():
    return FileResponse(storage.WEB / "index.html", headers={"Cache-Control": "no-cache"})


app.mount("/static", StaticFiles(directory=storage.WEB), name="static")


# --- meta & settings --------------------------------------------------------------------

@app.get("/api/meta")
def meta():
    cfg = config.load()
    return {"version": VERSION, "years": available_years(), "default_year": current_year(),
            "languages": [lang.info() for lang in LANGUAGES.values()],
            "default_language": cfg.default_language if cfg.default_language in LANGUAGES else "python",
            "session_set": bool(cfg.session), "timeout": cfg.timeout}


@app.get("/api/config")
def get_config():
    cfg = config.load()
    return {"session_set": bool(cfg.session), "session_hint": cfg.session[-4:] if cfg.session else "",
            "contact": cfg.contact, "python_path": cfg.python_path, "timeout": cfg.timeout,
            "default_language": cfg.default_language, "config_path": str(config.CONFIG_PATH)}


class ConfigUpdate(BaseModel):
    session: str | None = None          # None = keep, "" with clear_session = remove
    clear_session: bool = False
    contact: str | None = None
    python_path: str | None = None
    timeout: int | None = Field(None, ge=1, le=3600)
    default_language: str | None = None


@app.put("/api/config")
def put_config(update: ConfigUpdate):
    cfg = config.load()
    if update.clear_session:
        cfg.session = ""
    elif update.session:
        cfg.session = config.clean_session(update.session)
    if update.contact is not None:
        cfg.contact = update.contact.strip()
    if update.python_path is not None:
        cfg.python_path = update.python_path.strip().strip('"')
    if update.timeout is not None:
        cfg.timeout = update.timeout
    if update.default_language in LANGUAGES:
        cfg.default_language = update.default_language
    config.save(cfg)
    return get_config()


@app.post("/api/connection")
def connection():
    return client.check_connection()


# --- puzzles ----------------------------------------------------------------------------

@app.get("/api/calendar/{year}")
def calendar(year: int, lang: str = "python", force: bool = False):
    validate_day(year, 1)
    cal = client.calendar(year, force=force)
    lng = language(lang)
    for d in cal["days"]:
        d["has_solution"] = lng.solution_path(year, d["day"]).exists()
    return cal


@app.get("/api/puzzle/{year}/{day}")
def puzzle(year: int, day: int, refresh: bool = False):
    return client.puzzle(year, day, refresh=refresh)


@app.get("/api/input/{year}/{day}")
def puzzle_input(year: int, day: int):
    text = client.get_input(year, day)
    return {"text": text, "lines": len(text.rstrip("\n").split("\n")), "chars": len(text)}


class SubmitRequest(BaseModel):
    part: int
    answer: str


@app.post("/api/submit/{year}/{day}")
def submit(year: int, day: int, req: SubmitRequest):
    return client.submit(year, day, req.part, req.answer)


# --- solutions & tests ------------------------------------------------------------------

def _rel(path) -> str:
    return path.relative_to(storage.ROOT).as_posix()


@app.get("/api/solution/{year}/{day}")
def get_solution(year: int, day: int, lang: str = "python"):
    validate_day(year, day)
    lng = language(lang)
    path = lng.solution_path(year, day)
    created = False
    if not path.exists():
        title = f"Day {day}"
        try:
            title = client.puzzle(year, day)["title"]
        except AocError:
            pass
        storage.write_text(path, lng.template(year, day, title))
        created = True
    return {"code": path.read_text(encoding="utf-8"), "path": _rel(path), "abs_path": str(path), "created": created}


class SolutionUpdate(BaseModel):
    lang: str = "python"
    code: str


@app.put("/api/solution/{year}/{day}")
def put_solution(year: int, day: int, body: SolutionUpdate):
    validate_day(year, day)
    path = language(body.lang).solution_path(year, day)
    storage.write_text(path, body.code)
    return {"ok": True, "path": _rel(path)}


class TestCase(BaseModel):
    name: str = ""
    input: str = ""
    expected1: str = ""
    expected2: str = ""


@app.get("/api/tests/{year}/{day}")
def get_tests(year: int, day: int):
    validate_day(year, day)
    return storage.load_tests(year, day)


@app.put("/api/tests/{year}/{day}")
def put_tests(year: int, day: int, tests: list[TestCase]):
    validate_day(year, day)
    storage.save_tests(year, day, [t.model_dump() for t in tests])
    return {"ok": True}


# --- editor services --------------------------------------------------------------------

class CodeRequest(BaseModel):
    code: str
    path: str | None = None
    line: int = 1
    column: int = 0


@app.post("/api/lang/{lang}/diagnostics")
def diagnostics(lang: str, req: CodeRequest):
    return {"items": language(lang).diagnostics(req.code, req.path)}


@app.post("/api/lang/{lang}/complete")
def complete(lang: str, req: CodeRequest):
    try:
        return {"items": language(lang).complete(req.code, req.path, req.line, req.column)}
    except (AocError, LanguageError):
        raise
    except Exception:  # never let a completion engine hiccup surface as an error popup
        return {"items": []}


@app.post("/api/lang/{lang}/hover")
def hover(lang: str, req: CodeRequest):
    try:
        return {"markdown": language(lang).hover(req.code, req.path, req.line, req.column)}
    except (AocError, LanguageError):
        raise
    except Exception:
        return {"markdown": None}


@app.post("/api/lang/{lang}/signature")
def signature(lang: str, req: CodeRequest):
    try:
        return {"signature": language(lang).signature(req.code, req.path, req.line, req.column)}
    except (AocError, LanguageError):
        raise
    except Exception:
        return {"signature": None}


@app.post("/api/lang/{lang}/format")
def format_code(lang: str, req: CodeRequest):
    return {"code": language(lang).format(req.code, req.path)}


# --- running ----------------------------------------------------------------------------

class RunRequest(BaseModel):
    year: int
    day: int
    lang: str = "python"
    mode: Literal["input", "tests"] = "input"
    parts: list[int] = [1]


@app.post("/api/run")
def run(req: RunRequest):
    validate_day(req.year, req.day)
    lng = language(req.lang)
    path = lng.solution_path(req.year, req.day)
    if not path.exists():
        raise AocError("There is no solution file for this day yet.", 404)
    parts = [p for p in req.parts if p in (1, 2)] or [1]

    jobs: list[dict] = []
    if req.mode == "input":
        data = client.get_input(req.year, req.day)
        for p in parts:
            jobs.append({"id": f"input-{p}", "part": p, "input": data, "kind": "input", "label": "Puzzle input"})
    else:
        tests = [t for t in storage.load_tests(req.year, req.day) if t.get("input", "").strip()]
        if not tests:
            raise AocError("No tests yet - add an example in the Tests tab.", 400)
        for i, t in enumerate(tests, 1):
            for p in parts:
                expected = str(t.get(f"expected{p}", "")).strip()
                if expected:
                    jobs.append({"id": f"test{i}-{p}", "part": p, "input": t["input"], "kind": "test",
                                 "label": t.get("name") or f"Test {i}", "expected": expected})
        if not jobs:  # no expected values yet: just show what part 1 returns
            for i, t in enumerate(tests, 1):
                jobs.append({"id": f"test{i}-1", "part": 1, "input": t["input"], "kind": "test",
                             "label": t.get("name") or f"Test {i}", "expected": None})

    run_id = uuid.uuid4().hex[:12]
    jobs_path = storage.RUNS / f"{run_id}.json"
    storage.write_json(jobs_path, [{"id": j["id"], "part": j["part"], "input": j["input"]} for j in jobs])
    cmd = lng.run_command(path, jobs_path)
    return StreamingResponse(
        runner.stream(run_id, cmd, jobs, config.load().timeout, cwd=path.parent, cleanup=[jobs_path]),
        media_type="application/x-ndjson", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@app.post("/api/run/{run_id}/stop")
def stop(run_id: str):
    return {"stopped": runner.stop(run_id)}
