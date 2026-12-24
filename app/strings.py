"""UI text lives in strings/en.json so the wording can be changed without touching code.
`t("nav.files")`, `t("x", n=3)`; missing keys return the key itself (easy to spot)."""
import json
from functools import lru_cache
from typing import Any

from .config import ROOT_DIR

STRINGS_FILE = ROOT_DIR / "strings" / "en.json"


@lru_cache(maxsize=1)
def _load() -> dict:
    return json.loads(STRINGS_FILE.read_text(encoding="utf-8"))


def get(key: str) -> Any:
    node: Any = _load()
    for part in key.split("."):
        if not isinstance(node, dict) or part not in node:
            return None
        node = node[part]
    return node


def t(key: str, **kw) -> Any:
    value = get(key)
    if value is None:
        return key
    if isinstance(value, str) and kw:
        try:
            return value.format(**kw)
        except (KeyError, IndexError, ValueError):
            return value
    return value


def plural(n: int, one_key: str, many_key: str) -> str:
    return t(one_key, n=n) if n == 1 else t(many_key, n=n)
