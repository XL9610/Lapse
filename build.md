# Windows review steps

## LC-AC18 (camera white balance jumps on Moonset, LC-R14)

Needs `LAPSE_LIGHTCRAFT_CLI` and `LAPSE_FOOTAGE_FUJI_MOONSET` in `.env.local`.

1. `gh pr checkout <PR number>`
2. `uv run python tools/review.py LC-AC18`

The recipe runs steps 1 to 4 on the Moonset footage in a temp project (a `lapse-lc-ac18-` folder
under the system temp folder; nothing is written into the footage folder), prints the text output
and the summary's `wb_jumps`, and writes `lc-ac18.json` into that temp folder (its path is the last
line printed). Expected: suggested range 244-521, one printed line
`相机白平衡在剪辑范围内变了 2 处（第 261 帧 …、第 480 帧 …）…`, and `wb_jumps` with 2 items at frames
261 and 480 with `delta` about -0.137 and -0.049; the last line reads `LC-AC18 PASS`.
