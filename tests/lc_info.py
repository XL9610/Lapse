"""The stand-in answers to the two LightCraft calls `run_headless` makes before step 1 (LC-R1,
LC-R16): `lightcraft-cli --version` and `run --demo lens.databaseStatus` (no library)."""

import json
import subprocess

VERSION = "0.23.0"


def lens_status(lenses=0, state="idle", directory=None):
    return {"dir": directory, "download": {"state": state}, "lenses": lenses}


def info_reply(args, version=VERSION, lenses=0, state="idle"):
    """The finished process for those two calls, else None (not one of them)."""
    if len(args) == 2 and args[1] == "--version":
        text = f"lightcraft-cli {version}\n".encode()
        return subprocess.CompletedProcess(args, 0, text, b"")
    if list(args[1:4]) == ["run", "--demo", "lens.databaseStatus"]:
        envelope = {"ok": True, "result": lens_status(lenses, state)}
        return subprocess.CompletedProcess(args, 0, (json.dumps(envelope) + "\n").encode(), b"")
    return None


def no_profile(monkeypatch):
    """The window's step 3 without the fixed profile, for tests whose subject is the key frame
    library (base.json, import, rating): the profile has its own tests with the full stand-in."""
    from functools import partial

    from lapse import ui_session
    from lapse.step3 import prepare_step3

    monkeypatch.setattr(ui_session, "prepare_step3", partial(prepare_step3, fixed_look=False))
