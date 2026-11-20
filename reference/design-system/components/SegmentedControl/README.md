# SegmentedControl

在 2–4 个互斥视图之间切换，例如预览器的「原片 / 预览 / 对比」。

- 传入 `options: [{ value, label?, icon?, title? }]`，以及受控的 `value` + `onChange` 或非受控的 `defaultValue`；`label` 给整组一个读屏名称。
- 只切换「看什么」，不要用它触发会写文件的操作。
- 选中项用 `bg-400` 底 + `ink` 文字；不要给选中项换成琥珀色。
