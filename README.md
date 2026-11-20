# Lapse

A timelapse workbench for [LightCraft](https://github.com/storytold/lightcraft), in the way LRTimelapse works with Lightroom: grade keyframes in LightCraft, and Lapse handles metering, keyframe transitions, exposure smoothing, visual deflicker and the video.

Status: skeleton only. Requirements are in [`spec/`](spec/00-overview.md).

## Development

```
uv sync
uv run pytest
uv run ruff check
```

Tests that need the RAW footage, LightCraft or a display are skipped unless configured; copy `.env.example` to `.env.local` and see `spec/92-footage.md`.
