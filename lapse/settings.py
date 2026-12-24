"""The settings page, which is also the first-start guide (UI-R26): what it looks up, stores and
shows. No Qt; `lapse.ui_session.Session` opens it and `lapse.app` has its file dialogs.

`look` runs in the background: it checks a file the user just chose, stores it when it is good, and
then finds and asks every program for its version. `settings_state` turns the result into the JSON
the page draws. The values are stored in `~/.lapse/settings.json` (`lapse.i18n.write_settings`)
and read back through `lapse.env.setting`, so a running step and the command line use them too.
"""

import os
import time
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from typing import Any

from lapse import __version__, i18n, updates
from lapse.env import setting
from lapse.export import FfmpegNotFoundError, ffmpeg_version, find_ffmpeg
from lapse.guard import make_dir, run
from lapse.i18n import LANGUAGES, t, write_settings
from lapse.lightcraft import (
    APP_VAR,
    CLI_VAR,
    PROGRAM_NAMES,
    VersionCheck,
    check_version,
    find_lightcraft,
    lens_count,
    lightcraft_config,
    programs_in,
)

TIMEOUT = 15.0  # seconds all the programs together get to answer
SYSTEM = "system"  # the language choice that stores nothing
VARIABLES = (APP_VAR, CLI_VAR)


@dataclass(frozen=True)
class Programs:
    """What `look` found. An empty path means not found; `confirmed` that the two LightCraft paths
    come from the environment or the settings, not only from the search."""

    cli: str = ""
    app: str = ""
    confirmed: bool = False
    check: VersionCheck | None = None  # None: no LightCraft
    lenses: int | None = None
    ffmpeg: str = ""
    ffmpeg_version: str = ""
    refused: tuple[str, str] | None = None  # title and sentence: the chosen file was not taken
    # a LightCraft file an environment variable names that is not there: (file name, variable)
    gone: tuple[tuple[str, str], ...] = ()

    @property
    def version(self) -> str | None:
        return None if self.check is None else self.check.version

    @property
    def alert(self) -> str:
        """What is wrong with this LightCraft in one sentence, or ""."""
        if self.gone:
            file, variable = self.gone[0]
            return t("settings.lightcraft.gone_text", file=file, variable=variable)
        if self.check is None or self.check.state == "ok":
            return ""
        if self.check.version is None:
            return t("settings.lightcraft.broken_text", file=Path(self.cli).name)
        return self.check.message

    @property
    def usable(self) -> bool:
        """Whether the user may take it: a version `check_version` allows."""
        return self.version is not None and self.check.state in ("ok", "warning") and not self.gone


def look(picked: tuple[str, str] | None = None) -> Programs:
    """Find the programs and ask their versions; first check and store ``picked``, a kind
    ("lightcraft" or "ffmpeg") and the file the user chose for it. Never raises `OSError`."""
    try:
        cwd = make_dir(i18n.settings_file().parent, parents=True, exist_ok=True)
    except OSError as error:
        return Programs(refused=unsaved(error))
    deadline = time.monotonic() + TIMEOUT
    runner = partial(run, cancelled=lambda: time.monotonic() > deadline)
    try:
        refused = None if picked is None else _take(*picked, cwd, runner)
    except OSError as error:
        refused = unsaved(error)
    config = lightcraft_config()
    pair = (config.cli, config.app)
    if config.missing:
        known = [path.parent for path in pair if path is not None]
        found = find_lightcraft(*known) or (None, None)
        pair = tuple(path or other for path, other in zip(pair, found, strict=True))
    cli, app = pair
    # a path from the settings file that is not there already counts as not set (`env.setting`)
    gone = tuple(
        (path.name, var)
        for var, path in zip((CLI_VAR, APP_VAR), pair, strict=True)
        if path is not None and os.environ.get(var) and not os.path.isfile(path)
    )
    complete = cli is not None and app is not None and not any(v == CLI_VAR for _, v in gone)
    try:
        ffmpeg = str(find_ffmpeg())
    except FfmpegNotFoundError:
        ffmpeg = ""
    return Programs(
        cli=str(cli or ""),
        app=str(app or ""),
        confirmed=config.configured,
        check=check_version(cwd, runner=runner, cli=cli) if complete else None,
        lenses=lens_count(cli, cwd, runner=runner) if complete else None,
        ffmpeg=ffmpeg,
        ffmpeg_version=ffmpeg_version(ffmpeg, cwd, runner=runner) if ffmpeg else "",
        refused=refused,
        gone=gone,
    )


def _take(kind: str, file: str, cwd: Path, runner) -> tuple[str, str] | None:
    """Store the chosen ``file``, or say why not (title, sentence). A file with another name than
    the program's is never started."""
    path = Path(file)
    if kind == "ffmpeg":
        if path.stem.lower() == "ffmpeg" and ffmpeg_version(path, cwd, runner=runner):
            write_settings(ffmpeg=str(path))
            return None
    elif path.name.lower() in PROGRAM_NAMES and (pair := programs_in(path.parent)):
        if check_version(cwd, runner=runner, cli=pair[0]).version is not None:
            use_lightcraft(*pair)
            return None
    return t(f"settings.{kind}.wrong"), t(f"settings.{kind}.wrong_text", file=path.name)


def unsaved(error: OSError) -> tuple[str, str]:
    """Title and sentence: the settings file could not be written."""
    folder = i18n.settings_file().parent
    return t("settings.unsaved"), t("settings.unsaved_text", folder=folder, reason=error)


def use_lightcraft(cli: str | Path, app: str | Path) -> None:
    write_settings(lightcraft_cli=str(cli), lightcraft_app=str(app))


def _given(*variables: str) -> list[str]:
    """Those of ``variables`` that the environment (or `.env.local`) gives."""
    return [var for var in variables if setting(var)[1] == "env"]


def _row(kind: str, paths: list[str], note: str, alert: bool, *variables: str) -> dict[str, Any]:
    given = _given(*variables)
    notes = [{"text": note, "alert": alert}] if note else []
    if given:
        names = t("lc.list_sep").join(given)
        notes.append({"text": t("settings.from_env", names=names), "alert": False})
    locked = len(given) == len(variables)  # nothing here is left to change
    return {
        "id": kind,
        "name": t(f"settings.{kind}.name"),
        "paths": [path for path in paths if path],
        "none": t("settings.not_found"),
        "notes": notes,
        "choose": t(f"settings.{kind}.choose"),
        "enabled": not locked,
    }


def _condition(found: Programs) -> tuple[str, str, str]:
    """The tone, title and sentence of the screen at the top."""
    if found.refused is not None:
        return ("amber", *found.refused)
    if found.gone:
        return "amber", t("settings.lightcraft.gone"), found.alert
    if found.check is None:
        return "amber", t("settings.lightcraft.missing"), t("settings.lightcraft.missing_text")
    if found.version is None:
        return "amber", t("settings.lightcraft.broken"), found.alert
    if found.alert:
        return "amber", t("settings.lightcraft.version"), found.alert
    key = "ready" if found.confirmed else "found"
    title = t(f"settings.lightcraft.{key}", version=found.version)
    return "ok", title, t(f"settings.lightcraft.{key}_text")


def _lightcraft_note(found: Programs) -> str:
    if found.version is None:
        return ""
    if found.lenses:
        lenses = t("settings.lenses.some", count=found.lenses)
    else:
        lenses = t(f"settings.lenses.{'unknown' if found.lenses is None else 'none'}")
    return t("settings.lightcraft.note", version=found.version, lenses=lenses)


def settings_state(found: Programs | None, busy: bool, photos_root: Path) -> dict[str, Any]:
    """The page's JSON. ``found`` is the last `look` (None before the first ends), ``busy`` whether
    one is running and ``photos_root`` the folder the folder screen starts from."""
    first = found is None or not found.confirmed
    found = found or Programs()
    if busy:
        tone, title, text = "plain", t("settings.busy"), t("settings.busy_text")
    else:
        tone, title, text = _condition(found)
    ffmpeg_note = (
        t("settings.ffmpeg.note", version=found.ffmpeg_version)
        if found.ffmpeg_version
        else t("settings.ffmpeg.missing_text")
    )
    default = setting("LAPSE_PHOTOS_DIR")[1] == ""
    photos_note = t(f"settings.photos.{'default' if default else 'note'}")
    rows = [
        _row("lightcraft", [found.app, found.cli], _lightcraft_note(found), False, *VARIABLES),
        _row("ffmpeg", [found.ffmpeg], ffmpeg_note, not found.ffmpeg_version, "LAPSE_FFMPEG"),
        _row("photos", [str(photos_root)], photos_note, False, "LAPSE_PHOTOS_DIR"),
    ]
    if busy and not found.cli:  # nothing is known yet: say nothing about it
        for row in rows[:2]:
            row["none"], row["notes"] = "…", []
    given = os.environ.get(i18n.ENV_VAR, "").strip().lower()
    in_env = given in LANGUAGES
    chosen = given if in_env else i18n.read_language() or SYSTEM
    coming = i18n.pending_language()  # chosen in this run, shown only after a restart
    return {
        "label": "SETUP" if first else "SETTINGS",
        "title": t("settings.first" if first else "settings.title"),
        "condition": {"tone": tone, "title": title, "text": text},
        "rows": rows,
        "download": None
        if busy or (found.check is not None and not found.alert)
        else {"label": t("settings.download"), "orange": found.check is None},
        "language": {
            "name": t("settings.language.name"),
            "options": [
                {"value": code, "label": t(f"settings.language.{code}"), "selected": code == chosen}
                for code in (*LANGUAGES, SYSTEM)
            ],
            "enabled": not in_env,
            "note": t("settings.from_env", names=i18n.ENV_VAR)
            if in_env
            else t("settings.language.note")
            if coming is None
            else t("settings.language.restart", name=t(f"settings.language.{coming}")),
            "restart": coming is not None,
        },
        "updates": {
            "name": t("settings.updates.name"),
            "options": [
                {
                    "value": value,
                    "label": t(f"param.{value}"),
                    "selected": (value == "on") == updates.enabled(),
                }
                for value in ("on", "off")
            ],
            "enabled": True,
            "note": t("settings.updates.note", version=__version__),
        },
        "search": {"label": t("settings.search"), "enabled": not busy},
        "close": t("settings.later" if first else "settings.close"),
        "use": t("settings.use") if first and found.usable and not busy else None,
    }
