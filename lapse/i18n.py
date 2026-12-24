"""Interface language (spec/18-i18n.md): the Chinese and English tables and the one lookup `t`.

The tables are `lang/zh.json` and `lang/en.json`, one flat object each, id to text. The language is
fixed on first use (`language`): `LAPSE_LANG`, then the `language` key of `~/.lapse/settings.json`,
then the system language. The tables are read at the first `t` call, never at import.
"""

import json
import locale
import os
import sys
from collections.abc import Mapping
from functools import cache
from importlib import resources
from pathlib import Path
from string import Formatter
from typing import Any

LANGUAGES = ("zh", "en")
FALLBACK = "zh"
ENV_VAR = "LAPSE_LANG"
STRICT_VAR = "LAPSE_I18N_STRICT"

_NO_LANGUAGE = ("C", "POSIX")  # the locale names that say no language
_language: str | None = None
_strict: bool | None = None
_written = False  # a language choice was stored in this run


def settings_file() -> Path:
    """The per-user settings file, resolved at call time (tests point it at a temp file)."""
    return Path.home() / ".lapse" / "settings.json"


def _valid(value: Any) -> str | None:
    """The language code in `value` (spaces around it and upper case are allowed), or None."""
    if not isinstance(value, str):
        return None
    value = value.strip().lower()
    return value if value in LANGUAGES else None


def _from_locale(system_locale: str | None) -> str:
    if not isinstance(system_locale, str):
        return "en"
    code = system_locale.strip().replace("-", "_").split(".")[0].split("_")[0].lower()
    return "zh" if code == "zh" or code.startswith("chinese") else "en"


def _read_settings(file: Path) -> dict[str, Any]:
    try:
        data = json.loads(Path(file).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def resolve(env: Mapping[str, str], settings_file: Path | None, system_locale: str | None) -> str:
    """`zh` or `en`: the first valid of `env["LAPSE_LANG"]`, the settings file's `language`, then
    the system language (any `zh` locale gives `zh`, anything else or unreadable gives `en`)."""
    chosen = _valid(env.get(ENV_VAR))
    if chosen is None and settings_file is not None:
        chosen = _valid(_read_settings(settings_file).get("language"))
    return chosen or _from_locale(system_locale)


def _windows_ui_locale() -> str | None:
    try:
        import ctypes

        lang_id = ctypes.windll.kernel32.GetUserDefaultUILanguage()  # type: ignore[attr-defined]
        return locale.windows_locale.get(lang_id)
    except (AttributeError, OSError):
        return None


def system_locale() -> str | None:
    """The system language name: on Windows the UI language (`locale.getlocale()` there gives a
    name such as `Chinese (Simplified)_China`), then `locale.getlocale()`, then `LC_ALL`/`LANG`;
    None when none can be read."""
    if sys.platform == "win32":
        name = _windows_ui_locale()
        if name:
            return name
    try:
        name = locale.getlocale()[0]
    except (ValueError, TypeError):
        name = None
    if name and name not in _NO_LANGUAGE:
        return name
    for var in ("LC_ALL", "LC_MESSAGES", "LANG"):
        value = os.environ.get(var)
        if value and value not in _NO_LANGUAGE and not value.startswith("C."):
            return value
    return None


def language() -> str:
    """The language of this run, resolved once on first use and then cached."""
    global _language
    if _language is None:
        _language = resolve(os.environ, settings_file(), system_locale())
    return _language


def set_language(code: str) -> None:
    """For tests only: force the language of this run."""
    global _language
    if code not in LANGUAGES:
        raise ValueError(f"unknown language {code!r}")
    _language = code


def reset() -> None:
    """For tests only: forget the resolved language and the strict switch."""
    global _language, _strict, _written
    _language = None
    _strict = None
    _written = False


def set_strict(value: bool | None) -> None:
    """For tests only: strict mode raises for a missing id or a wrong parameter set."""
    global _strict
    _strict = value


def strict() -> bool:
    return os.environ.get(STRICT_VAR) == "1" if _strict is None else _strict


def read_language() -> str | None:
    """The `language` key of the settings file, or None (no file, no key, an invalid value)."""
    return _valid(_read_settings(settings_file()).get("language"))


def write_language(value: str | None) -> None:
    """Store `language` in the settings file; None removes it (follow the system)."""
    if value is not None and value not in LANGUAGES:
        raise ValueError(f"language must be one of {LANGUAGES}, not {value!r}")
    global _written
    write_settings(language=value)
    _written = True


def pending_language() -> str | None:
    """The language the next start will use, when a choice stored in this run makes it another
    than the one this run shows (the window is not redrawn in it); else None."""
    if not _written:
        return None
    coming = resolve(os.environ, settings_file(), system_locale())
    return None if coming == language() else coming


def read_settings() -> dict[str, Any]:
    """Every key of the settings file; a missing or broken file is empty."""
    return _read_settings(settings_file())


def write_settings(**changes: str | bool | None) -> None:
    """Store `changes` in the settings file, keeping its other keys; None removes a key and a
    broken file is rewritten."""
    from lapse.guard import make_dir, write_text

    file = settings_file()
    data = _read_settings(file)
    for key, value in changes.items():
        data.pop(key, None)
        if value is not None:
            data[key] = value
    make_dir(file.parent, parents=True, exist_ok=True)
    write_text(file, json.dumps(data, ensure_ascii=False, indent=2))


@cache
def _table(code: str) -> dict[str, str]:
    path = resources.files("lapse") / "lang" / f"{code}.json"
    return json.loads(path.read_text(encoding="utf-8"))


def _names(text: str) -> set[str]:
    return {name for _, name, _, _ in Formatter().parse(text) if name}


def t(id: str, **params: Any) -> str:
    """The text of `id` in the current language with `params` filled in."""
    table = _table(language())
    text = table.get(id)
    if text is None:
        if strict():
            raise KeyError(f"no text for id {id!r} in {language()}")
        text = _table(FALLBACK).get(id)
        if text is None:
            return id
    if strict():
        names, given = _names(text), set(params)
        if id.endswith((".one", ".other")):
            given.discard("count")  # `tn` always passes it; a plural text need not show it
            names.discard("count")
        if names != given:
            raise KeyError(f"id {id!r} takes {sorted(names)}, got {sorted(params)}")
    try:
        return text.format(**_one_stop(text, params))
    except (KeyError, IndexError, ValueError):
        if strict():
            raise
        return text


STOPS = (chr(0x3002), ".")  # the full stops of the two languages


def _one_stop(text: str, params: dict[str, Any]) -> dict[str, Any]:
    """``params`` for ``text``, without the full stop at the end of a value that ``text`` follows
    with its own (an error's sentence put before "You can run it again"): one stop, not two. An
    ellipsis stays."""
    out = dict(params)
    for name, value in params.items():
        shown = str(value) if isinstance(value, BaseException) else value
        if not isinstance(shown, str) or not shown.endswith(STOPS) or shown.endswith(".."):
            continue
        if any("{" + name + "}" + stop in text for stop in STOPS):
            out[name] = shown[:-1]
    return out


def texts(*prefixes: str) -> dict[str, str]:
    """The raw texts (placeholders not filled) of the current language whose id starts with one of
    `prefixes`, for the page, which fills them itself."""
    return {id: text for id, text in _table(language()).items() if id.startswith(prefixes)}


def tn(id: str, count: int, **params: Any) -> str:
    """`t` for a count: id `<id>.one` when `count` is 1, else `<id>.other`; `{count}` is filled."""
    return t(f"{id}.{'one' if count == 1 else 'other'}", count=count, **params)
