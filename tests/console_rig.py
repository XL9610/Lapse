"""The child process of the console tests in tests/test_run.py: `lapse run` in a console of its own
that is told to stop while photos render.

`python console_rig.py ctrl_c|close PHOTOS FOLDER HOLD`: the project, the output and the numbers
of the started programs go to FOLDER. Three previews are made, then every render is a program that
runs while the file HOLD exists. Once three of them run, Ctrl+C is pressed or the console window is
closed.
"""

import ctypes
import sys
import threading
import time
from pathlib import Path

from mcp_rig import SLEEPER
from test_run import Rig

import lapse.__main__ as entry
from lapse import guard, headless

CTRL_C, WM_CLOSE = 0, 0x10


class LongRenders(Rig):
    def __init__(self, footage, key, folder, hold):
        super().__init__(footage)
        self.key, self.folder, self.hold = key, folder, hold
        self.renders, self.counting = 0, threading.Lock()

    def __call__(self, args, *, outputs, cwd, cancelled=None):
        if args[1] == "render":
            with self.counting:
                self.renders += 1
                number = self.renders
            if number == 7:
                while len(list((self.folder / "pids").iterdir())) < 3:
                    time.sleep(0.05)
                self.press()
            if number > 3:
                program = [sys.executable, "-c", SLEEPER, self.hold, self.folder / "pids"]
                guard.run(program, outputs=[cwd], cwd=cwd, cancelled=cancelled)
        return super().__call__(args, outputs=outputs, cwd=cwd, cancelled=cancelled)

    def press(self):
        if self.key == "close":
            console = ctypes.windll.kernel32.GetConsoleWindow()
            ctypes.windll.user32.PostMessageW(console, WM_CLOSE, 0, 0)
        else:
            ctypes.windll.kernel32.GenerateConsoleCtrlEvent(CTRL_C, 0)


def main() -> int:
    key, (footage, folder, hold) = sys.argv[1], map(Path, sys.argv[2:])
    rig = LongRenders(footage, key, folder, hold)
    entry.run_headless = lambda options, **kwargs: headless.run_headless(
        options, reader=rig.reader, decoder=rig.decoder, runner=rig, **kwargs
    )
    # a Ctrl+C that the parent process ignores would be ignored here too
    ctypes.windll.kernel32.SetConsoleCtrlHandler(None, False)
    return entry.main(["run", str(footage), "--project", str(folder), "-o", str(folder / "x.mp4")])


if __name__ == "__main__":
    raise SystemExit(main())
