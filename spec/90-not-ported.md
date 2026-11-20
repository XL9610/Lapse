# 90 不移植清单

REA 仓库（`timelapse-editor/`）中以下内容不进入 Lapse。`reference/` 里即使有对应的代码，也不要移植。

| 编号 | 不移植的内容 | 原因 |
|---|---|---|
| **NP-R1** | 自研调色滑杆（曝光、对比度、高光、阴影、色温、色调等）及其界面 | 调色只在 LightCraft 里做（00 §1） |
| **NP-R2** | 调色预览：`ProxyStore`、`preview.py` 的调色渲染、拖动滑杆时的实时预览 | 同上；预览图由 LightCraft 渲染（VIS-R1） |
| **NP-R3** | `raw_render.py` 里的调色部分（`apply_recipe` 的各项滑杆）。只移植解码、黑边裁切、锁定白平衡和固定基础影调曲线，供测光、浏览图和备用渲染使用 | 同上 |
| **NP-R5** | 圣杯修正（`holygrail.py`）、源亮度去闪（`deflicker.py`）、旧的视觉去闪（`visual.py`），以及 `lightcraft.py` 中按整体曝光迭代的视觉去闪（`visual_deflicker`、`--visual-passes`） | 被 level（TR-R5）和按亮度段的视觉去闪（VIS-R6）取代；只调整体曝光修不掉局部跳变 |
| **NP-R6** | 读取 LightCraft 的 `catalog.log` | 改用官方命令（LC-R5） |
| **NP-R7** | Lightroom XMP 的读写和同步 | v1 不做（00 §2） |
| **NP-R8** | 旧的 `desktop.py` Bridge、`app.js` 和 GUI 冒烟脚本 | 界面按 17-ui 重写；只移植设计系统组件和 `lapse://` 协议处理的思路 |
| **NP-R9** | REA 的测试文件 | 按本 spec 的验收项重新写 |

## 后续删除

- **NP-R4**　**删除备用渲染（EXP-R8）。** 前置条件：验收票"三组素材用 LightCraft + 视觉去闪出片"中的 [人工] 项，已由所有者看过并认可。满足之后，单独开一张票删除 EXP-R8 及其测试，并把 EXP-R2 中的"渲染引擎"选项标为作废。
