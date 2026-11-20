# PanelSection

侧栏和检查器里可折叠的分区：标题、右侧的 `meta` 和可选的 `actions`。

- 传入 `title`、`meta`（数量或一行摘要，例如「1,248 帧 · 16:48–18:11 · 4 s」）、`metaTone="attention"`（meta 是需要处理的状态时，琥珀色）、`actions`（小号 quiet 按钮）、`children`。
- 不属于当前步骤的分区用 `defaultOpen={false}` 折叠，让 `meta` 当一行摘要；`flush` 去掉左右内边距，给整行可点击的列表用。
- 分区之间只用 `line` 发丝线分隔，不加卡片、不加阴影。
