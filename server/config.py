"""User settings, stored outside the project folder so the session cookie never ends up in git
or in a synced folder: %APPDATA%\\AocStudio\\config.toml (override with AOC_STUDIO_CONFIG)."""
from __future__ import annotations

import os
import tomllib
from dataclasses import asdict, dataclass, fields
from pathlib import Path


def _config_path() -> Path:
    if os.environ.get("AOC_STUDIO_CONFIG"):
        return Path(os.environ["AOC_STUDIO_CONFIG"])
    base = os.environ.get("APPDATA") or os.path.expanduser("~/.config")
    return Path(base) / "AocStudio" / "config.toml"


CONFIG_PATH = _config_path()


@dataclass
class Config:
    session: str = ""          # adventofcode.com session cookie
    contact: str = ""          # sent in the User-Agent, as AoC asks automated tools to do
    python_path: str = ""      # interpreter for running solutions; empty = the IDE's own Python
    timeout: int = 60          # seconds before a run is killed
    default_language: str = "python"


def load() -> Config:
    try:
        with open(CONFIG_PATH, "rb") as f:
            data = tomllib.load(f)
    except (FileNotFoundError, tomllib.TOMLDecodeError):
        return Config()
    known = {f.name for f in fields(Config)}
    return Config(**{k: v for k, v in data.items() if k in known})


def _toml_value(value) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    text = str(value).replace("\r", "").replace("\n", "")
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


def save(cfg: Config) -> None:
    CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    lines = ["# AoC Studio settings. Contains your adventofcode.com session cookie - keep it private."]
    lines += [f"{key} = {_toml_value(value)}" for key, value in asdict(cfg).items()]
    CONFIG_PATH.write_text("\n".join(lines) + "\n", encoding="utf-8")


def clean_session(value: str) -> str:
    value = value.strip().strip(";").strip()
    if value.lower().startswith("session="):
        value = value[len("session="):]
    return value.strip()
