# reference/ (read-only)

Prototype code copied from the earlier REA repository on 2026-11-21, kept only as a guide for porting. Three hard-coded local paths were replaced by placeholders (`<LAPSE_LIGHTCRAFT_CLI>`, `<FOOTAGE>`); nothing else was changed. Nothing here is imported, linted or tested. The owner deletes this folder once everything has been ported.

| File | Look here for | Spec |
|---|---|---|
| `importer.py` | EXIF reading, natural sort, `shutter_seconds` | SEQ-R1, SEQ-R2 |
| `measure.py`, `analysis.py`, `proxy.py` (`_resize_linear` only) | Metering and browse images | SEQ-R3, SEQ-R4 |
| `raw_render.py` | RAW decode, black-border crop, fixed base look | SEQ-R3, EXP-R8; grading parts are NP-R3 |
| `level.py` | Exposure smoothing with pixel-confirmed steps | TR-R5 |
| `lightcraft.py` | LightCraft CLI calls, interpolation, as-shot WB probing, rendering | LC, TR-R1, TR-R4; `catalog.log` reading is NP-R6, `visual_deflicker` is NP-R5 |
| `pipeline.py`, `model.py` | How trim range and level were wired | SEQ-R6, TR-R4 |
| `export.py` | ffmpeg call, atomic publish, cancel | EXP-R5, EXP-R6 |
| `design-system/` | UI tokens, fonts and components | 17-ui |

Not copied: `render.py` and `preview.py` (only a cancel exception and the grading preview, NP-R2), the old desktop app (NP-R8). `ProxyStore` inside `proxy.py` is NP-R2.
