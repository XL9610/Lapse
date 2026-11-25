"""The `lapse mcp` server child process of tests/test_mcp.py, with the stand-ins of test_run.

Started with `python -c`; the settings arrive in environment variables: `RIG_FOOTAGE` is the
footage folder, `RIG_HOLD` a file that holds every export render (step 7) while it exists (the
stand-in then runs a sleeper program through the guard, which writes its pid into `RIG_PIDS`), and
`RIG_PORTRAIT` is set for portrait frames.
"""

import os
import sys
from pathlib import Path

from test_run import Rig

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
    def __call__(self, args, *, outputs, cwd, cancelled=None):
        hold = os.environ.get("RIG_HOLD")
        exporting = args[1] == "render" and Path(args[args.index("-o") + 1]).parent.name == "render"
        if exporting and hold and Path(hold).exists():
            guard.run(
                [sys.executable, "-c", SLEEPER, hold, os.environ["RIG_PIDS"]],
                outputs=[cwd],
                cwd=cwd,
                cancelled=cancelled,
            )
        return super().__call__(args, outputs=outputs, cwd=cwd, cancelled=cancelled)


def main() -> None:
    rig = HeldRig(Path(os.environ["RIG_FOOTAGE"]))
    rig.portrait = bool(os.environ.get("RIG_PORTRAIT"))
    serve(reader=rig.reader, decoder=rig.decoder, runner=rig)


if __name__ == "__main__":
    main()
