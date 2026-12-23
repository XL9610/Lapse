# Fixtures (reference answers)

Exported on 2026-11-21 on Windows by `tools/export_fixtures.py`, using the REA prototype code (`reference/`) and LightCraft 0.21.1, not this package. The files under `lightcraft/` were recorded again on 2026-12-23 with LightCraft 0.23.0 (spec 12 LC-R1, LC-R9; #283): they are real LightCraft output and do not depend on the REA code. Tests compare new code against these numbers. Do not edit or regenerate them to make a test pass (spec 92 FT-R2).

| File | Source |
|---|---|
| `footage/<set>/frames.csv` | EXIF via REA `importer.read_exif` (plus sub-second time, exposure program and model read with exifread); `lum_ev` via REA `measure.measure_frame`. Sorted by capture time, then file name. |
| `footage/fuji_sunset/render_bands.csv` | VIS-R3 on the 1280 px LightCraft render of all 1045 frames (camera defaults of the first frame, TR-R3; level on; no visual deflicker). Re-exported 2026-11-21. |
| `footage/skytree_sunrise/render_bands.csv` | VIS-R3 on the 1920 px LightCraft render, camera defaults of the first frame (TR-R3), level on, frames 0–297 (trimmed), no visual deflicker. |
| `footage/skytree_sunrise/render_bands_deflickered.csv` | The same frames after the tone-curve deflicker prototype (VIS-R6, radius 7). |
| `lightcraft/camera_defaults_<set>.json` | TR-R3 base: the set's first frame imported into a throwaway library, `develop.reset` (drops any XMP, LC-R11), then `develop.get`. `source` names the frame. |
| `lightcraft/*.json` | Real `lightcraft-cli` output (LC-R9). A throwaway library imported DSC00180 (as-shot WB) and DSC00163 (set to 4800 K, exposure −0.4) from the Fuji sunset folder. Local paths are replaced by placeholders. |
| `lightcraft/develop_get_mask_*.json` | Real `develop.get` output with one mask, for KI-13 (mask transitions), recorded with LightCraft 0.23.0 (2026-12-23; first recorded with 0.21.1) on a scratch copy of the Fuji sunset RAW (nothing written in the footage folder). `linear_DSC00163` / `linear_DSC00180`: the same linear mask "Sky" at two keyframes (2026-11-25; exposure −0.45/−0.3, amount 80/70, start y 0.25/0.31, end y 0.54/0.60). `radial_DSC00163`: one radial mask "Sun", made with `develop.reset`, `mask.add {kind: radial, center: [0.62, 0.35], rx: 0.18, ry: 0.12, angle: 15, feather: 50}` (`center` must be an `[x, y]` list: an `{x, y}` object is silently ignored), `mask.adjust {exposure: −0.6, amount: 75}`. |

`lightcraft/look/` (12 files, recorded 2026-12-24 with LightCraft 0.23.0 on Windows from copies of the three footage sets, spec 12 LC-R17 to LC-R20; #284): the stderr text of probe renders at long edge 960 with `LIGHTCRAFT_PROFILE=1` (`<set>-plain-<n>.stderr.txt` rendered with no profile applied, `<set>-calibrated-<n>.stderr.txt` with a calibrated profile) and the results of `profile.import` (first and again) and `profiles.camera` for the Dawn and Sunset profiles. Line endings normalised; the only path in them is the neutral `C:\x\library\...`. Nothing else in the fixtures changed.

Footage sets: `fuji_sunset`, `skytree_sunrise`, `fuji_moonset` (spec 92 §2).
