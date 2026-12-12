"""Tests for the translations of the Paperless-ngx integration."""

import json
from pathlib import Path
import re
from typing import Any

import pytest

TRANSLATIONS = (
    Path(__file__).parent.parent
    / "custom_components"
    / "paperless_ngx"
    / "translations"
)


def _flatten(strings: dict[str, Any], prefix: str = "") -> dict[str, str]:
    """Return the strings of a translation file by their dotted keys."""
    flat: dict[str, str] = {}
    for key, value in strings.items():
        if isinstance(value, dict):
            flat |= _flatten(value, f"{prefix}{key}.")
        else:
            flat[f"{prefix}{key}"] = value
    return flat


def _load(language: str) -> dict[str, str]:
    """Return the flattened strings of one language."""
    return _flatten(json.loads((TRANSLATIONS / f"{language}.json").read_text("utf-8")))


@pytest.mark.parametrize(
    "language",
    [path.stem for path in sorted(TRANSLATIONS.glob("*.json")) if path.stem != "en"],
)
def test_translation_complete(language: str) -> None:
    """Every translation has the keys and placeholders of the English one."""
    english = _load("en")
    translated = _load(language)

    assert translated.keys() == english.keys()
    for key, text in english.items():
        assert set(re.findall(r"{\w+}", translated[key])) == set(
            re.findall(r"{\w+}", text)
        ), key
