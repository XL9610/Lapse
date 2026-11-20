# FrameTable

逐帧表格：帧号、文件名、时间、快门、ISO、光圈、亮度、曝光、关键帧、XMP 状态。

- 传入 `from` / `count`（或直接传 `rows`）、`selected` + `onSelect`、`exposureOffset`、`syncOf(frame) => state`、`height`（超出滚动，表头固定）。
- 等宽字体只给帧号和快门 / ISO / 光圈；时间、亮度、曝光用无衬线 + tabular-nums，全部右对齐。
- XMP 列只显示异常（未写入、有改动、冲突），正常留空。跳变的快门 / ISO 加粗并带灰色 ▲。
- 选中行：`bg-400` 底 + 左侧 2px `ink` 竖条；行高 `row`（24px）。
