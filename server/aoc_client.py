"""Talks to adventofcode.com: calendar, puzzle text, inputs and answer submission.

Follows the site's automation guidelines: everything worth keeping is cached (inputs are
downloaded exactly once), requests are throttled, and a descriptive User-Agent is sent.
"""
from __future__ import annotations

import re
import threading
import time
from datetime import datetime, timezone
from urllib.parse import urljoin

import httpx
from bs4 import BeautifulSoup

from . import VERSION, config, storage

BASE = "https://adventofcode.com"
FIRST_YEAR = 2015


class AocError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.message = message
        self.status = status


# --- calendar arithmetic -------------------------------------------------------------------

def days_in_year(year: int) -> int:
    return 12 if year >= 2025 else 25  # since 2025 Advent of Code has 12 puzzles


def unlock_time(year: int, day: int) -> datetime:
    return datetime(year, 12, day, 5, 0, tzinfo=timezone.utc)  # midnight US Eastern


def is_unlocked(year: int, day: int) -> bool:
    return datetime.now(timezone.utc) >= unlock_time(year, day)


def current_year() -> int:
    now = datetime.now(timezone.utc)
    return now.year if now >= unlock_time(now.year, 1) else now.year - 1


def available_years() -> list[int]:
    return list(range(datetime.now(timezone.utc).year, FIRST_YEAR - 1, -1))


def validate_day(year: int, day: int) -> None:
    if not FIRST_YEAR <= year <= datetime.now(timezone.utc).year:
        raise AocError(f"Unknown year {year}", 404)
    if not 1 <= day <= days_in_year(year):
        raise AocError(f"{year} has no day {day}", 404)


def require_unlocked(year: int, day: int) -> None:
    if not is_unlocked(year, day):
        at = unlock_time(year, day).astimezone()
        raise AocError(f"Day {day} of {year} unlocks on {at:%d.%m.%Y at %H:%M} (local time).", 403)


# --- HTML parsing --------------------------------------------------------------------------

def _parse_calendar(html: str, year: int) -> tuple[dict[int, int], str | None]:
    soup = BeautifulSoup(html, "html.parser")
    stars: dict[int, int] = {}
    for a in soup.find_all("a", href=True):
        m = re.fullmatch(rf"/{year}/day/(\d+)", a["href"])
        if not m:
            continue
        label = (a.get("aria-label") or "").lower()
        classes = a.get("class") or []
        if "two stars" in label or "calendar-verycomplete" in classes:
            n = 2
        elif "one star" in label or "calendar-complete" in classes:
            n = 1
        else:
            n = 0
        day = int(m[1])
        stars[day] = max(stars.get(day, 0), n)
    user = None
    user_el = soup.select_one("header div.user")
    if user_el:
        user = next((s.strip() for s in user_el.strings if s.strip()), None)
    return stars, user


def _clean(article, page_url: str) -> None:
    """Strip anything active from AoC's article HTML and make links absolute."""
    for tag in article.find_all(["script", "style", "iframe", "form", "object", "embed"]):
        tag.decompose()
    for tag in article.find_all(True):
        for attr in list(tag.attrs):
            if attr.lower().startswith("on"):
                del tag[attr]
        if tag.name == "a":
            href = (tag.get("href") or "").strip()
            if not href or href.lower().startswith("javascript:"):
                tag.attrs.pop("href", None)
                continue
            tag["href"] = urljoin(page_url, href)
            tag["target"] = "_blank"
            tag["rel"] = "noopener noreferrer"


def _example(article, part: int) -> dict:
    """Best guess at a part's example: first <pre> block and the last highlighted value."""
    pre = article.find("pre")
    expected = None
    for node in article.select("code > em, em > code"):
        text = node.get_text().strip()
        if text and "\n" not in text and len(text) <= 40:
            expected = text
    return {"part": part, "input": pre.get_text() if pre else None, "expected": expected}


def _parse_puzzle(html: str, year: int, day: int) -> dict:
    soup = BeautifulSoup(html, "html.parser")
    url = f"{BASE}/{year}/day/{day}"
    articles = soup.select("article.day-desc")
    if not articles:
        raise AocError("Could not find the puzzle text on the page.", 502)
    h2 = articles[0].find("h2")
    title = h2.get_text().strip().strip("-").strip() if h2 else f"Day {day}"
    examples = [_example(a, i) for i, a in enumerate(articles, 1)]
    for a in articles:
        _clean(a, url)
    answers = []
    for p in soup.select("main p"):
        if p.get_text().startswith("Your puzzle answer was"):
            code = p.find("code")
            if code:
                answers.append(code.get_text().strip())
    return {"year": year, "day": day, "title": title, "url": url,
            "parts": [str(a) for a in articles], "examples": examples, "answers": answers}


def _message_text(html: str) -> str:
    soup = BeautifulSoup(html, "html.parser")
    node = soup.select_one("main article") or soup.select_one("main") or soup
    text = " ".join(node.get_text(" ").split())
    return re.sub(r"\s*\[[^\]]*\]", "", text).strip()


# --- client --------------------------------------------------------------------------------

class AocClient:
    MIN_INTERVAL = 1.0      # seconds between any two requests
    CALENDAR_TTL = 600      # seconds a fetched calendar is reused

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._last = 0.0
        self._calendar: dict[int, tuple[float, dict[int, int], str | None]] = {}

    @staticmethod
    def _user_agent(cfg: config.Config) -> str:
        contact = f"; contact: {cfg.contact}" if cfg.contact else ""
        return f"aoc-studio/{VERSION} (local Advent of Code IDE{contact})"

    def _request(self, method: str, path: str, *, need_session: bool = False, data=None) -> httpx.Response:
        cfg = config.load()
        if need_session and not cfg.session:
            raise AocError("No session cookie set. Open Settings and paste your adventofcode.com "
                           "session cookie.", 401)
        cookies = {"session": cfg.session} if cfg.session else {}
        with self._lock:
            wait = self.MIN_INTERVAL - (time.monotonic() - self._last)
            if wait > 0:
                time.sleep(wait)
            try:
                with httpx.Client(timeout=20, follow_redirects=True, cookies=cookies,
                                  headers={"User-Agent": self._user_agent(cfg)}) as http:
                    return http.request(method, BASE + path, data=data)
            except httpx.HTTPError as exc:
                raise AocError(f"Could not reach adventofcode.com: {exc}", 502) from exc
            finally:
                self._last = time.monotonic()

    # calendar ---------------------------------------------------------------------------
    def calendar(self, year: int, force: bool = False) -> dict:
        cfg = config.load()
        remote: dict[int, int] = {}
        user = None
        warning = None
        if cfg.session and is_unlocked(year, 1):
            cached = self._calendar.get(year)
            if cached and not force and time.time() - cached[0] < self.CALENDAR_TTL:
                _, remote, user = cached
            else:
                try:
                    r = self._request("GET", f"/{year}")
                    if r.status_code == 200:
                        remote, user = _parse_calendar(r.text, year)
                        self._calendar[year] = (time.time(), remote, user)
                    else:
                        warning = f"Calendar request failed ({r.status_code})."
                except AocError as exc:
                    warning = exc.message
        local = storage.local_stars(year)
        days = [{"day": d,
                 "unlocked": is_unlocked(year, d),
                 "unlock_at": unlock_time(year, d).isoformat(),
                 "stars": max(remote.get(d, 0), local.get(d, 0))}
                for d in range(1, days_in_year(year) + 1)]
        return {"year": year, "days": days, "user": user, "warning": warning}

    def check_connection(self) -> dict:
        r = self._request("GET", f"/{current_year()}", need_session=True)
        if r.status_code != 200:
            return {"ok": False, "message": f"adventofcode.com answered {r.status_code}."}
        stars, user = _parse_calendar(r.text, current_year())
        if not user:
            return {"ok": False, "message": "Not logged in - the session cookie is invalid or expired."}
        self._calendar[current_year()] = (time.time(), stars, user)
        return {"ok": True, "user": user, "message": f"Logged in as {user}."}

    # puzzle -----------------------------------------------------------------------------
    def puzzle(self, year: int, day: int, refresh: bool = False) -> dict:
        validate_day(year, day)
        require_unlocked(year, day)
        path = storage.puzzle_path(year, day)
        cached = storage.read_json(path, None)
        cfg = config.load()
        if cached and not refresh:
            recent = time.time() - cached.get("fetched_at", 0) < 60
            part2_missing = (len(cached["parts"]) < 2
                             and storage.get_answers(year, day).get("1", {}).get("correct"))
            gained_session = bool(cfg.session) and not cached.get("with_session")
            if recent or not (cfg.session and (part2_missing or gained_session)):
                return self._with_answers(cached)
        r = self._request("GET", f"/{year}/day/{day}")
        if r.status_code == 404:
            raise AocError("Puzzle not found - is the day unlocked yet?", 404)
        if r.status_code != 200:
            raise AocError(f"adventofcode.com answered {r.status_code}", 502)
        puzzle = _parse_puzzle(r.text, year, day)
        puzzle["with_session"] = bool(cfg.session)
        puzzle["fetched_at"] = time.time()
        storage.write_json(path, puzzle)
        for part, answer in enumerate(puzzle["answers"], 1):
            storage.record_answer(year, day, part, answer, True)
        return self._with_answers(puzzle)

    @staticmethod
    def _with_answers(puzzle: dict) -> dict:
        known = storage.get_answers(puzzle["year"], puzzle["day"])
        return {**puzzle, "known": known}

    # input ------------------------------------------------------------------------------
    def get_input(self, year: int, day: int) -> str:
        path = storage.input_path(year, day)
        if path.exists():
            return path.read_text(encoding="utf-8")
        validate_day(year, day)
        require_unlocked(year, day)
        r = self._request("GET", f"/{year}/day/{day}/input", need_session=True)
        if r.status_code == 200 and not r.text.startswith("Puzzle inputs differ by user"):
            storage.write_text(path, r.text)
            return r.text
        if r.status_code in (400, 500) or r.text.startswith("Puzzle inputs differ by user"):
            raise AocError("adventofcode.com rejected the session cookie - it is probably expired. "
                           "Paste a fresh one in Settings.", 401)
        if r.status_code == 404:
            raise AocError("The input is not available yet.", 404)
        raise AocError(f"Downloading the input failed ({r.status_code}).", 502)

    # submit -----------------------------------------------------------------------------
    def submit(self, year: int, day: int, part: int, answer: str) -> dict:
        validate_day(year, day)
        require_unlocked(year, day)
        answer = answer.strip()
        if not answer:
            raise AocError("The answer is empty.")
        if part not in (1, 2):
            raise AocError("Part must be 1 or 2.")
        known = storage.get_answers(year, day).get(str(part), {})
        if known.get("correct"):
            same = known["correct"] == answer
            msg = f"Part {part} is already solved with {known['correct']}."
            if not same:
                msg += f" {answer} is different."
            return {"status": "already_solved", "correct": same, "message": msg}
        for wrong in known.get("wrong", []):
            if wrong["answer"] == answer:
                hint = f" (it was {wrong['hint']})" if wrong.get("hint") else ""
                return {"status": "duplicate", "correct": False,
                        "message": f"You already tried {answer}{hint}. It was not sent again."}

        r = self._request("POST", f"/{year}/day/{day}/answer", need_session=True,
                          data={"level": str(part), "answer": answer})
        if r.status_code != 200:
            raise AocError(f"Submitting failed: adventofcode.com answered {r.status_code}.", 502)
        text = _message_text(r.text)
        lower = text.lower()
        if "that's the right answer" in lower:
            storage.record_answer(year, day, part, answer, True)
            self._calendar.pop(year, None)
            return {"status": "correct", "correct": True, "message": text}
        if "answer too recently" in lower:
            m = re.search(r"you have (.+?) left to wait", lower)
            return {"status": "wait", "correct": False, "message": text, "wait": m.group(1) if m else None}
        if "not the right answer" in lower:
            hint = "too high" if "too high" in lower else "too low" if "too low" in lower else None
            storage.record_answer(year, day, part, answer, False, hint)
            return {"status": "wrong", "correct": False, "hint": hint, "message": text}
        if "solving the right level" in lower:
            self._calendar.pop(year, None)
            return {"status": "wrong_level", "correct": False, "message": text}
        return {"status": "unknown", "correct": False, "message": text[:600]}
