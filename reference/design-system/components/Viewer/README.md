# Viewer

中间的大预览：工具栏（原片 / 预览 / 对比、逐帧、播放、16:9、信息、缩放）加上居中的照片。

- 传入 `frame`、`data`（序列，默认 `Lapse.demoSequence()`）、`playing` + `onPlay` / `onPrev` / `onNext`、`mode` 或 `defaultMode`、`exposureOffset`。
- **16:9 裁切线**（`crop` / `defaultCrop`，工具栏「16:9」）：按 `sourceAspect`（默认 3:2）和 `outputAspect`（默认 16:9）压暗会被裁掉的上下区域，标出「上下各裁 7.8%」。默认在主工作区打开。
- **信息叠层**（`info` / `defaultInfo`，工具栏「信息」或按 `I`）：帧计数和 EXIF。默认关闭——帧号和时间已经在播放头和检查器标题里。叠层一律 `data-theme="dark"` + `scrim`。
- 照片四周是 `bg-000`，保持中性。预览里的照片是程序生成的占位图（`Lapse.Scene`）。
