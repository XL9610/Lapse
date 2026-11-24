"""Entry point: `uv run lapse` or `python -m lapse`. The workbench is not built yet."""

import argparse

from lapse import __version__
from lapse.env import load_env_local


def main(argv: list[str] | None = None) -> int:
    load_env_local()
    parser = argparse.ArgumentParser(prog="lapse")
    parser.add_argument("--version", action="version", version=f"lapse {__version__}")
    parser.parse_args(argv)
    print(f"lapse {__version__}: the workbench is not implemented yet (see spec/).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
