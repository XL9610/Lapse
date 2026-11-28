# Lapse: rules for agents

- `spec/` is the only source of requirements. It is read-only for agents: never edit it. If a requirement looks wrong or two items conflict, stop and say so in the PR or issue.
- `reference/` is old prototype code kept only for porting. Read-only: never edit, import or test it. Port behaviour into `lapse/` as the spec describes; the spec wins where they differ. Do not port anything listed in `spec/90-not-ported.md`.
- `ui/` holds the owner's visual design for the workbench and the export dialog (spec 17 UI-R10). Read-only: never edit it. It is canvas source, not app code: do not import or copy it into `lapse/`. Start from the rendered images in `ui/previews/`; take exact values from the `.dc.html` sources. Match its look exactly (layout, panel, screens, keys, colours, fonts, radii); behaviour, states and wording come from the spec.
- `lapse/ui_state.py` is the Qt-free function that builds the complete UI state JSON (UI-R1); `lapse/app.py` is the QWebEngine window and the only UI module that imports PySide6. `python -m lapse ui` (or `uv run lapse ui`) opens it; `import lapse`, `run`, `status` and `mcp` must not import PySide6. The window starts in standby and has no folder dialog (UI-R21); until the folder-loading flow of #151 exists, `uv run lapse ui <folder>` opens existing data (a folder with `project.json`, or a photo folder whose `.lapse` has one) for acceptance.
- `lapse/ui_session.py` is the Qt-free open flow of the UI (lock with opener `ui`, recent list); `lapse/recent.py` holds the recent list, stored per user in `~/.lapse/recent.json` (written only through `guard`, after a project is open).
- `lapse/web/` is the front end, the control panel of `ui/`: `index.html`, `app.js` (React + htm, no build step), `design-system/lapse.css` and the fonts in `design-system/fonts/` (Doto and IBM Plex Mono with their OFL licences, UI-R1a), all file references, nothing inlined, no network. `lapse/web/vendor/` holds the pinned React, ReactDOM and htm files and their licences (versions, URLs and hashes in `VERSIONS.md`); `lapse/web/design-system/fonts/VERSIONS.md` records the fonts the same way (file, family, version, source URL, SHA-256). Update either only by replacing the pinned files and licence files together.
- `tests/fixtures/` holds reference answers exported from the old code and real LightCraft output. Never regenerate or edit them to make a test pass; spec 92 FT-R2 says how they are refreshed.
- `lapse/core/` must not import PySide6 (OV-R1, OV-AC4). Put algorithms there as plain functions over numpy arrays and plain data.
- Every filesystem change goes through the single guarded writer of PRJ-R5: `lapse/guard.py`. Call `guard.init` with the project's footage folders before any write; until then every write is refused. Use only its operations (`write_bytes`, `write_text`, `delete`, `remove_dir`, `make_dir`, `move`, `replace`, `save_image`, `save_npy`, `remove_link`, `run`), which call `check_write` first. `remove_link` removes a symlink or junction itself without following it; `delete` and `remove_dir` act on the resolved path. `run` is the only way to start an external program: callers declare every output path and the working directory, and pass the arguments as a list. `run` also accepts a `cancelled` check: once it is true, the program is terminated, reaped and `guard.RunCancelled` is raised. `lapse/export.py` is the one module that calls ffmpeg (OV-R3). Never import `subprocess` outside the guard. `move` and `replace` retry a `PermissionError` every 50 ms for up to 1 s (PRJ-R8) after the path checks pass once. Never write inside a footage folder, with one exception: its first-level `.lapse` sub-folder, where the project data lives (PRJ-R1, PRJ-R5). ARW, XMP and everything else in a footage folder stay untouchable.
- The reference region (SEQ-R9): `lapse/core/meter.py` holds the 48 x 32 metering grid (`meter_grid`, `align_region`, `region_lum`); `lapse/sequence_cache.py` writes it with the same decode as `lum` to `cache/meter_grid.npy` (row for row as `cache/frames.csv`) and `effective_lum` is the only place a region is applied to `lum`. `Project.region` stores it; `run --region X0,Y0,X1,Y1|none` sets it and `run --remeter` decodes again the frames of an older project that lack a grid row. `frames.csv`'s `lum_ev` column always stays the whole-frame value.
- Project state is persisted only through `lapse/project.py`: call its `save` after every state change. The model and its `project.json` codec are in `lapse/core/project.py`.
- No hard-coded drive letters or local paths (OV-R4). Paths come from `.env.local` (spec 92 §1); `lapse/env.py` `load_env_local` is the only loader of it, and the LightCraft paths are read through `lapse/lightcraft.py`.
- Test markers: `footage`, `lightcraft`, `gui` (spec 00 §3.2). Unmarked tests must pass on Ubuntu without footage, LightCraft or a display.
- Before finishing: `uv run ruff check`, `uv run ruff format --check`, `uv run pytest` all pass.
- An issue that has a [人工] acceptance item: register its artifact in `tools/review.py` and write the exact Windows steps in `build.md` (spec 00 §6 rule 3).

## Software factory

`/factory run` builds every open GitHub issue labeled `factory` through
intake → spec → build → gate → review → approve, one PR per issue. State is in
`factory/jobs/` (gitignored); `factory/bin/job` is its only writer. Checks:
`factory/checks.sh`. Dashboard: `cd factory && python3 -m http.server`, then
open http://localhost:8000/dashboard.html.

Each job works in its own git worktree, a full checkout of the repo at
`.worktrees/<job-id>` (gitignored). A tool run from the repo root that doesn't
read `.gitignore` sees those copies too; exclude `.worktrees/` in its config.
