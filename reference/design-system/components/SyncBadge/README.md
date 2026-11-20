# SyncBadge

XMP / Lightroom 同步状态。正常状态安静，只有需要处理的状态才有颜色。

| `state` | 文字 | 样子 |
| --- | --- | --- |
| `unwritten` | 未写入 | 虚线框，中性 |
| `written` | 已写入 XMP | 中性，无底色 |
| `synced` | 已同步 | 中性，无底色（列表里干脆不显示） |
| `modified` | 3 个关键帧有改动 | `amber` 文字 + `amber-soft` 底 |
| `conflict` | 1 个关键帧冲突 | `danger` 文字 + `danger-soft` 底 |

- 传入 `state`、`count`（生成「N 个关键帧有改动 / 冲突」）、`onClick` + `action`（变成按钮，例如「· 读取」直接触发读取）、`label` 覆盖文字。
- `compact` 只显示图标（文字进 `title`），用在表格和列表里，并且只给异常状态用。
