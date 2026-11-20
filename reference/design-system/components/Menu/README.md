# Menu

··· 菜单：把低频、有风险的操作收起来，让主路径上只剩一个主按钮。

- 传入 `items: [{ label, icon?, hint?, hintTone?: 'attention', disabled?, tone?: 'danger', shortcut?, onSelect }]`，用 `'-'` 插入分隔线；`label` 是按钮的读屏名称；`align="left"` 让弹层向右展开，`up` 向上展开。
- 有 `children` 时显示为带文字的下拉按钮，否则是 ··· 图标按钮。
- 禁用项必须在 `hint` 里写明原因和后果，需要处理的原因用 `hintTone: 'attention'`（琥珀）。会丢数据的项用 `tone: 'danger'` 并在 `hint` 写清楚丢什么。
- 点外面或按 Esc 关闭。
