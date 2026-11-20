# FilmStrip

预览器下方的胶片条：以当前帧为中心、每隔 `step` 帧取一张，附近的关键帧会被吸附显示。

- 传入 `current`、`onSelect(frame)`、`step`（默认 12）、`count`（奇数；不传按宽度自动）、`attention`（有待读取改动的关键帧，菱形变琥珀）、`data`。
- 当前帧：2px `ink` 内描边；关键帧：右上角中性 ◆。
- 它覆盖的范围要在 LumaTimeline 上标出来：`range = Lapse.filmRange(current, count, step, n)`，传给时间线的 `range`，两条轴的比例就能对上。
