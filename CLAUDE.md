# Lapse: rules for agents

- `spec/` is the only source of requirements. It is read-only for agents: never edit it. If a requirement looks wrong or two items conflict, stop and say so in the PR or issue.
- `reference/` is old prototype code kept only for porting. Read-only: never edit, import or test it. Port behaviour into `lapse/` as the spec describes; the spec wins where they differ. Do not port anything listed in `spec/90-not-ported.md`.
- `tests/fixtures/` holds reference answers exported from the old code and real LightCraft output. Never regenerate or edit them to make a test pass; spec 92 FT-R2 says how they are refreshed.
- `lapse/core/` must not import PySide6 (OV-R1, OV-AC4). Put algorithms there as plain functions over numpy arrays and plain data.
- Every write to disk goes through the single guarded writer of PRJ-R5 once it exists. Never write inside a footage folder.
- No hard-coded drive letters or local paths (OV-R4). Paths come from `.env.local` (spec 92 §1).
- Test markers: `footage`, `lightcraft`, `gui` (spec 00 §3.2). Unmarked tests must pass on Ubuntu without footage, LightCraft or a display.
- Before finishing: `uv run ruff check`, `uv run ruff format --check`, `uv run pytest` all pass.
- An issue that has a [人工] acceptance item: register its artifact in `tools/review.py` and write the exact Windows steps in `build.md` (spec 00 §6 rule 3).
