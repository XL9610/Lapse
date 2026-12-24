"""The child process of the console tests in tests/test_run.py: `lapse run` in a console of its own
that is told to stop while photos render.

`python console_rig.py ctrl_c|close PHOTOS FOLDER HOLD`: the project, the output and the numbers
of the started programs go to FOLDER. The first probe render of the fixed profile is made, then
every probe render (they run four at a time) is a program that runs while the file HOLD exists.
Once two of them run, Ctrl+C is pressed or the console window is closed.

`python console_rig.py ctrl_c:export|close:export ...`: the render route of LightCraft 0.23.0
(the script of `app.export` lines run for each render library, spec 12 LC-R19). Each library's first
export is a program that is started the way `guard.run` starts a script (`on_line`, streamed) and
runs while HOLD exists. Once both run, Ctrl+C is pressed or the console window is closed.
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

    def __call__(self, args, *, outputs, cwd, cancelled=None, env=None, on_line=None):
        if (
            args[1] == "render" and "--settings" not in args
        ):  # the probe renders of the fixed profile
            with self.counting:
                self.renders += 1
                number = self.renders
            if number == 3:  # the second program is running by now: press once two run
                threading.Thread(target=self.press_when_two_run, daemon=True).start()
            if number > 1:
                program = [sys.executable, "-c", SLEEPER, self.hold, self.folder / "pids"]
                guard.run(program, outputs=[cwd], cwd=cwd, cancelled=cancelled)
        return super().__call__(
            args, outputs=outputs, cwd=cwd, cancelled=cancelled, env=env, on_line=on_line
        )

    def press_when_two_run(self):
        while len(list((self.folder / "pids").iterdir())) < 2:
            time.sleep(0.05)
        self.press()

    def press(self):
        if self.key == "close":
            console = ctypes.windll.kernel32.GetConsoleWindow()
            ctypes.windll.user32.PostMessageW(console, WM_CLOSE, 0, 0)
        else:
            ctypes.windll.kernel32.GenerateConsoleCtrlEvent(CTRL_C, 0)


class LongExports(Rig):
    """The render libraries' exports: the first export of each library is a real program run
    through the streaming route of `guard.run`."""

    def __init__(self, footage, key, folder, hold):
        super().__init__(footage)
        self.key, self.folder, self.hold = key, folder, hold
        self.started, self.counting = 0, threading.Lock()
        self.render_libraries.hold = self.held

    def held(self, args, cancelled, out):
        with self.counting:
            self.started += 1
            number = self.started
        if number == 2:  # the other library is in its export too: press once both programs run
            threading.Thread(target=self.press_when_both_run, daemon=True).start()
        cwd = out.parent.parent
        program = [sys.executable, "-c", SLEEPER, self.hold, self.folder / "pids"]
        guard.run(program, outputs=[cwd], cwd=cwd, cancelled=cancelled, on_line=lambda text: None)

    def press_when_both_run(self):
        while len(list((self.folder / "pids").iterdir())) < 2:
            time.sleep(0.05)
        LongRenders.press(self)


def main() -> int:
    mode, _, route = sys.argv[1].partition(":")
    key, (footage, folder, hold) = mode, map(Path, sys.argv[2:])
    rig = (LongExports if route == "export" else LongRenders)(footage, key, folder, hold)
    entry.run_headless = lambda options, **kwargs: headless.run_headless(
        options, reader=rig.reader, decoder=rig.decoder, runner=rig, **kwargs
    )
    # a Ctrl+C that the parent process ignores would be ignored here too
    ctypes.windll.kernel32.SetConsoleCtrlHandler(None, False)
    return entry.main(["run", str(footage), "--project", str(folder), "-o", str(folder / "x.mp4")])


if __name__ == "__main__":
    raise SystemExit(main())
