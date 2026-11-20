# ParamSlider

检查器里的显影参数。两种模式：可编辑滑块，和只读数值条。

- 通用：`label`、`min` / `max` / `step`、`value` + `onChange`（或 `defaultValue`）、`format`（如 `5650 K`）、`track="temp" | "tint"` 画渐变轨道；跨零的参数自动居中填充。
- **只读**（`readOnly`）：Lightroom 编辑这一步用，Lightroom 是唯一数据来源。没有手柄和关键帧开关，只有数值和一条刻度。
  - `pending`：Lightroom 里有未读取的新值 → 显示 `+0.42 → +0.55`，新值琥珀色，轨道上多一条琥珀刻度。
  - `changed`：读取后这项有变化 → 左侧 `ok` 竖条 + 「已更新」。
- **可编辑**：自动过渡、去闪烁等步骤用。右侧菱形是「为此参数打关键帧」开关（类似 After Effects）：`keyState="key"` 实心（此帧是关键帧），`"interp"` 空心（有动画、此帧是插值），`"none"` 平时隐藏、悬停才出现。传 `onKeyToggle` 处理点击。双击滑轨回到默认值。
- 参数名用 Lightroom 中文版的叫法，方便对照。
