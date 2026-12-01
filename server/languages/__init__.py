"""Registry of supported languages."""
from __future__ import annotations

from .base import Language, LanguageError
from .python import PythonLanguage

LANGUAGES: dict[str, Language] = {lang.id: lang for lang in (PythonLanguage(),)}

__all__ = ["LANGUAGES", "Language", "LanguageError"]
