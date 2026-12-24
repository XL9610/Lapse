"""The `lapse mcp` server child process of tests/test_mcp.py, with the stand-ins of test_run.

Started with `python -c`; the settings arrive in environment variables: `RIG_FOOTAGE` is the
footage folder, `RIG_HOLD` a file that holds every export render (step 7) while it exists (the
stand-in then runs a sleeper program through the guard, which writes its pid into `RIG_PIDS`), and
`RIG_PORTRAIT` is set for portrait frames. `RIG_WB_JUMP` (a frame number) makes the decoder give
the frames from there on a camera white balance that differs by 0.1 in log2(R/B), and every frame
of the folder is in the catalog (so the read-back covers the key frames). `RIG_NO_TIME` (a frame
number) is the photo that has no shooting time.
"""

import os
import sys
from pathlib import Path

from test_run import FOLDER_FRAMES, RECORDED, Rig, relative

from lapse import guard
from lapse.mcp_server import serve

SLEEPER = (
    "import os, sys, time\n"
    "hold, pids = sys.argv[1], sys.argv[2]\n"
    "Path = __import__('pathlib').Path\n"
    "Path(pids, f'{os.getpid()}.pid').write_text('x')\n"
    "while os.path.exists(hold):\n"
    "    time.sleep(0.05)\n"
)


class HeldRig(Rig):
    def __init__(self, footage):
        super().__init__(footage)
        self.render_libraries.hold = self.held

    def held(self, args, cancelled, out):
        """Before each export of step 7: a sleeper program stands for the running export."""
        hold = os.environ.get("RIG_HOLD")
        if out.parent.name == "render" and hold and Path(hold).exists():
            cwd = out.parent.parent
            guard.run(
                [sys.executable, "-c", SLEEPER, hold, os.environ["RIG_PIDS"]],
                outputs=[cwd],
                cwd=cwd,
                cancelled=cancelled,
            )


def main() -> None:
    rig = HeldRig(Path(os.environ["RIG_FOOTAGE"]))
    rig.portrait = bool(os.environ.get("RIG_PORTRAIT"))
    if os.environ.get("RIG_WB_JUMP"):
        at = int(os.environ["RIG_WB_JUMP"])
        plain = rig.decoder

        def decoder(path):
            image, wb = plain(path)
            if int(Path(path).stem[3:]) >= at:
                wb = [wb[0] * 2**0.1, *wb[1:]]
            return image, wb

        rig.decoder = decoder
        rig.default_grading = relative(RECORDED)  # LC-R14, LC-R15: a relative white balance scale
        rig.catalog = {f"DSC{i:04d}.ARW": 100 + i for i in range(FOLDER_FRAMES)}
    if os.environ.get("RIG_NO_TIME"):
        plain_reader, untimed = rig.reader, int(os.environ["RIG_NO_TIME"])

        def reader(path):
            tags = plain_reader(path)
            if int(Path(path).stem[3:]) == untimed:
                del tags["EXIF DateTimeOriginal"]
            return tags

        rig.reader = reader
    serve(reader=rig.reader, decoder=rig.decoder, runner=rig)


if __name__ == "__main__":
    main()
