"""Text lookup for core code, which stays pure: no Qt, no disk I/O, no import of `lapse.i18n`.

`lapse/__init__.py` registers the real translator (`lapse.i18n.t`) at run time. Until then, and
when nothing registers, `text` returns the id.
"""

from collections.abc import Callable
from typing import Any

_translator: Callable[..., str] | None = None


def register(translator: Callable[..., str] | None) -> None:
    """Set the function `text` calls; None goes back to returning the id."""
    global _translator
    _translator = translator


def text(id: str, **params: Any) -> str:
    return id if _translator is None else _translator(id, **params)
