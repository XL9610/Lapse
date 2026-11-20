# LightroomBridge

Lightroom 往返面板：只说现在该做哪一步，一个主按钮，其余收进菜单。

- 传入 `state`（同 SyncBadge）、`count`（有改动 / 冲突的关键帧数）、`folder`、`plugin: { installed, version } | null`、`defaultExpanded`，以及 `onReload` / `onWrite` / `onReveal`。
- 结构：应用名和文件夹 → 状态徽标（有改动时可点击读取）→ 「现在」：一句标题 + 一句说明 → 主按钮 + ··· 菜单 → 「查看完整步骤」（展开后是不编号的清单，完成项用实心对勾）→ 导出插件状态。
- 主按钮跟随状态：`modified` 只有「读取 Lightroom 改动」；`unwritten` 是「写入 XMP」；`conflict` 是「用 Lightroom 的值」，覆盖选项在菜单里标为 `danger`。
- **「写入 XMP」永远在菜单里**；`modified` 时禁用，提示「会覆盖 Lightroom 中 3 个关键帧的改动，先读取」。
- 只用文字「Lightroom Classic」指代应用，不放 Adobe 的图标。
