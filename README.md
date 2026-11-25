# Lapse

A timelapse workbench for [LightCraft](https://github.com/storytold/lightcraft), in the way LRTimelapse works with Lightroom: grade keyframes in LightCraft, and Lapse handles metering, keyframe transitions, exposure smoothing, visual deflicker and the video.

Status: skeleton only. Requirements are in [`spec/`](spec/00-overview.md).

## Headless run

`python -m lapse run` runs the seven workflow steps without a UI and writes an MP4:

```
uv run python -m lapse run FOOTAGE --project PROJECT -o OUT.mp4
```

Optional: `--range FIRST,LAST` (default: the suggested range), `--level 0-100` (default 100, 0 is off),
`--deflicker {auto,on,off}` (default auto), `--resolution {1080p,4k}` (default 1080p),
`--fps {24,25,30}` (default 30), `--crf 14-28` (default 18), `--engine {lightcraft,fallback}`
(default lightcraft; fallback is not implemented yet). It prints a start and an end line per step and
a summary, and exits 0; a failed step prints `步骤 N 失败: <name>: <message>` on stderr and exits 1.
LightCraft is configured as in `.env.local` (spec 92 §1).

## MCP server

`uv run python -m lapse mcp` starts a stdio MCP server (no network port) with five tools: `status`,
`run`, `cancel`, `scores` and `frame`. `run` takes the options of `lapse run` (`from_step` and
`to_step` for `--from` and `--to`, `range` as `[FIRST, LAST]`), starts the run in the background and
returns at once; poll `status` for the progress and the outcome. One run at a time; closing the
client cancels it.

## Development

```
uv sync
uv run pytest
uv run ruff check
```

Tests that need the RAW footage, LightCraft or a display are skipped unless configured; copy `.env.example` to `.env.local` and see `spec/92-footage.md`.
