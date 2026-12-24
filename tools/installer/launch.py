"""Start of the two installed programs (INS-R2): Lapse.exe is the window, lapse-cli.exe `lapse`."""

import ctypes
import sys
from pathlib import Path

from lapse.__main__ import main

kernel32 = ctypes.windll.kernel32
# Setup and the uninstaller wait for this name to be gone (AppMutex, INS-R7); Windows drops it when
# the program ends.
kernel32.CreateMutexW(None, False, "LapseRunning")
# PyInstaller points the DLL search at its own folder, and every program started inherits that
# (INS-R5; guard.run takes the same folders out of the environment). Lapse itself has loaded by now
# and finds the rest beside each module.
kernel32.SetDllDirectoryW(None)

window = Path(sys.executable).stem.lower() == "lapse"
raise SystemExit(main(["ui", *sys.argv[1:]] if window else None))
