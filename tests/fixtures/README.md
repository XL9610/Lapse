# Fixtures (reference answers)

Exported on 2026-11-21 on Windows by `tools/export_fixtures.py`, using the REA prototype code (`reference/`) and LightCraft 0.21.1, not this package. Tests compare new code against these numbers. Do not edit or regenerate them to make a test pass (spec 92 FT-R2).

| File | Source |
|---|---|
| `footage/<set>/frames.csv` | EXIF via REA `importer.read_exif` (plus sub-second time, exposure program and model read with exifread); `lum_ev` via REA `measure.measure_frame`. Sorted by capture time, then file name. |
| `footage/fuji_sunset/render_bands.csv` | VIS-R3 on the 1280 px LightCraft render of all 1045 frames (camera defaults of the first frame, TR-R3; level on; no visual deflicker). Re-exported 2026-11-21. |
| `footage/skytree_sunrise/render_bands.csv` | VIS-R3 on the 1920 px LightCraft render, camera defaults of the first frame (TR-R3), level on, frames 0–297 (trimmed), no visual deflicker. |
| `footage/skytree_sunrise/render_bands_deflickered.csv` | The same frames after the tone-curve deflicker prototype (VIS-R6, radius 7). |
| `lightcraft/camera_defaults_<set>.json` | TR-R3 base: the set's first frame imported into a throwaway library, `develop.reset` (drops any XMP, LC-R11), then `develop.get`. `source` names the frame. |
| `lightcraft/*.json` | Real `lightcraft-cli` output (LC-R9). A throwaway library imported DSC00180 (as-shot WB) and DSC00163 (set to 4800 K, exposure −0.4) from the Fuji sunset folder. Local paths are replaced by placeholders. |

Footage sets: `fuji_sunset`, `skytree_sunrise`, `fuji_moonset` (spec 92 §2).
