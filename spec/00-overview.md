# 00 总览

> 状态：v1 草案　日期：2026-11-20　来源：2026-11-19/20 grill 讨论，取代 REA 仓库 `timelapse-editor/docs/` 下全部规划文档。

## 1. 产品定位

Lapse 是一个延时摄影工作台，和 LightCraft 的关系就像 LRTimelapse 和 Lightroom 的关系：

- **LightCraft 负责显影和调色。** 用户只在 LightCraft 里调关键帧，最终每一帧都由 LightCraft 渲染。
- **Lapse 负责延时相关的一切**：打开序列、测光、剪辑范围、关键帧、读回调色并在关键帧之间过渡、曝光平滑、视觉预览、视觉去闪、合成视频。

Lapse 自己不提供调色滑杆。自研 RAW 解码只用于测光和浏览图；自研渲染路径只作为固定观感的备用导出（EXP-R8）。

## 2. 第一版范围

- **用户**：一个人（仓库所有者）。
- **平台**：Windows x64。
- **相机与格式**：索尼 ARW，光圈优先或快门优先拍摄。
- **LightCraft 版本**：锁定 0.21.1（LC-R1）。
- **不做**：Lightroom XMP 读写（LightCraft 不写 XMP，见 KI-3）、其他相机格式、安装包、多平台、AI 功能、云同步、ProRes 和 H.265、批量队列、运动裁切。

## 3. 技术选型

| 项 | 选择 |
|---|---|
| 语言 | Python 3.12 |
| 依赖管理 | uv（`pyproject.toml` + `uv.lock`） |
| 界面 | PySide6 + QWebEngine；前端为 React + htm，不需要构建步骤，依赖文件放在仓库内 |
| 测试 | pytest |
| lint 和格式化 | ruff |
| 类型检查 | v1 不加 |
| CI | GitHub Actions，Ubuntu 和 Windows 都跑 ruff + pytest |

### 3.1 代码分层

- **OV-R1**　核心算法（测光数学、乱帧检测、关键帧、插值、level、去闪计算、阈值判断）放在不 import Qt 的纯 Python 模块里。
- **OV-R2**　界面（Qt、QWebEngine、前端）只调用核心模块和任务层，不包含算法。
- **OV-R3**　调用外部程序（LightCraft、ffmpeg）的代码集中在各自的一个模块里。其余代码通过这个模块调用，便于用录制数据替代（LC-R9）。这些模块通过 PRJ-R5 检查模块的运行函数启动程序，不直接使用 `subprocess`。

### 3.2 测试标记

| 标记 | 含义 | 默认行为 |
|---|---|---|
| `footage` | 需要 F: 上的 RAW 原片 | 对应的素材环境变量未配置时跳过 |
| `lightcraft` | 需要真实调用 LightCraft | `LAPSE_LIGHTCRAFT_CLI` 未配置时跳过 |
| `gui` | 需要图形界面 | 默认跳过，加 `--gui` 才运行 |

没有标记的测试必须能在 WSL 和 CI 里、没有素材也没有 LightCraft 的情况下通过。

- **OV-AC1** [自动]　在没有任何素材和 LightCraft 的 Ubuntu 上，`uv run pytest` 全部通过或跳过，没有失败。
- **OV-AC2** [自动]　`uv run ruff check` 和 `uv run ruff format --check` 通过。
- **OV-AC3** [自动]　CI 在 Ubuntu 和 Windows 上都通过 OV-AC1 和 OV-AC2。
- **OV-AC4** [自动]　`lapse/core/` 下任何模块都不 import `PySide6`。用测试检查导入关系。
- **OV-AC5** [自动]　对比视频工具（§6 第 9 条）：用合成帧和 ffprobe 检查。完整版的帧率等于成片帧率、帧数为序列长度的 4 倍；局部版的分辨率等于裁切区域的原始尺寸，没有缩放；并排的列数等于版本数，每列上方有版本名，画面上有帧号（检查已知位置的像素确实有叠加内容）；另出的慢放版不替代这两个版本。

## 4. 环境

| 位置 | 用途 |
|---|---|
| Windows 本机 clone | 运行应用、调用 LightCraft、产出 [人工] 验收片、录制 LightCraft 数据 |
| WSL2 Ubuntu：`~/code/Lapse`（不放在 `/mnt/d` 下） | AI software factory 写代码、跑自动测试 |

- 两边通过 GitHub 同步，不共享工作目录。
- 素材路径和 LightCraft 路径写在仓库根目录的 `.env.local`，格式为 `KEY=VALUE`，该文件不进 git。具体变量名见 92-footage.md。
- **OV-R4**　代码里不出现任何写死的盘符或本机路径。

## 5. 仓库约定

- `spec/`：本规格，唯一的需求依据。对 agent 只读，在 factory 中列为受保护路径。
- `reference/`：从 REA 拷来的旧代码，只供移植时参考。对 agent 只读，在 factory 中列为受保护路径；不被 import，ruff 和 pytest 都排除。全部移植完之后由所有者手动删除。
- `ui/`：所有者定的界面设计稿（UI-R10），只供实现界面时对照外观；`ui/previews/` 是渲染图，可以直接看。对 agent 只读，在 factory 中列为受保护路径；不被 import。
- `tests/fixtures/`：用 REA 旧代码在 Windows 上从真实素材和 LightCraft 导出的数据，作为独立于新代码的参考答案，见 92-footage.md 和 LC-R9。
- `tools/review.py`：[人工] 验收产物的统一入口，`uv run python tools/review.py <验收编号>`。各验收项的出片逻辑由对应的票补上。
- `.gitattributes`：统一换行（`* text=auto`，脚本强制 LF），因为仓库同时 clone 在 Windows 和 WSL 两边。

## 6. 编号与流程规则

1. 需求编号写成 `前缀-R数字`，验收编号写成 `前缀-AC数字`。编号一旦发出就不修改、不复用；需求作废时标记"作废"并保留编号。
2. 前缀和文件的对应：OV 总览，WF 工作流，SEQ 序列，KF 关键帧，LC LightCraft，TR 过渡，VIS 视觉，EXP 导出，PRJ 项目，UI 界面，NP 不移植，KI 已知问题，FT 素材。
3. 验收项标 [自动] 或 [人工]。spec 只写要看到什么。factory 在 WSL 里读不到素材，也调用不了 LightCraft，没法自己产出 [人工] 验收的产物；所以 builder 在该 issue 的 `build.md` 里写出在 Windows 上生成产物的确切步骤：先 `gh pr checkout <PR 号>`，再运行哪条命令（统一为 `uv run python tools/review.py <验收编号>`），产物输出到哪里。所有者在 Windows 上执行并查看。
4. GitHub issue 只写：`Spec: spec/x.md；范围 SEQ-R1–R3、SEQ-AC1–AC4；Blocked by #n`，不抄 spec 内容。
5. 需求变动先改 spec。只有当某个 issue 负责的编号发生变化时才改那个 issue。factory 正在实现的 issue，不在中途修改它引用的 spec 条目。
6. 含 [人工] 验收项的 issue，由人审批合并：所有者看过产物再合并。范围里有带 `footage`、`lightcraft`、`gui` 标记的验收项时同样由人审批：这些测试在 WSL 和 CI 里都会跳过，由所有者在 Windows 上运行（`uv run pytest -m "footage or lightcraft"`，涉及 `gui` 的加 `uv run pytest -m gui --gui`），确认通过后再合并。
7. factory 的 UI 评审员在 v1 关闭，界面改动靠 [人工] 验收。
8. 一个 issue 完成的定义：[自动] 项全部通过，[人工] 项由所有者看过并认可，带 `footage`、`lightcraft`、`gui` 标记的项由所有者在 Windows 上运行并确认通过。测试数量和 agent 复审都不算完成。
9. [人工] 验收用的对比视频，默认按以下格式产出：
   - 用成片帧率播放，整段循环 4 遍，因为闪烁在正常速度下才看得出来；
   - 另出一个问题区域的局部版：按原始分辨率裁切，不缩小；
   - 多个版本左右并排，每一列上方标出版本名，并标出帧号；
   - 慢放版只作补充，不能替代以上两种。

   各验收项只需写明范围、比较哪些版本、问题区域在哪里。
