# WorkflowSteps

顶栏里的七步流程：导入 → 关键帧 → Holy Grail → Lightroom 编辑 → 自动过渡 → 视觉去闪烁 → 渲染。

- 传入 `current`（步骤 key 或序号）；默认之前的步骤都算完成，也可以用 `done: string[]` 精确指定。`onSelect(key, index)` 让用户跳回某一步。
- 自定义流程时传 `steps: [{ key, label }]`；标签保持 2–6 个字。
- 当前步骤：`ink` 数字块 + 底部 2px `ink` 线；完成：实心对勾（`done`）；未开始：描边数字。都不用彩色。
- 这里的 1–7 是唯一一套数字编号；面板里的子步骤不要再编号。
- 放在 `topbar`（44px）高度的容器里，背景 `bg-100`。
