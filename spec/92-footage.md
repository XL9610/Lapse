# 92 验收素材、环境变量和 fixture

## 1. 环境变量

写在仓库根目录的 `.env.local`（不进 git），格式为每行一个 `KEY=VALUE`。程序和 pytest 启动时读取；如果系统环境变量里已有同名变量，以系统环境变量为准。安装版不读 `.env.local`（INS-R4）。本文件不写任何实际路径。

四个路径（`LAPSE_LIGHTCRAFT_CLI`、`LAPSE_LIGHTCRAFT_APP`、`LAPSE_FFMPEG`、`LAPSE_PHOTOS_DIR`）按这个顺序取第一个有的（#291）：系统环境变量 → `.env.local` → 用户设置 `~/.lapse/settings.json`（UI-R26）→ 自动找到的。空的变量当作没有。设置里的路径现在不存在时也当作没有（网络位置连不上或拒绝登录时也一样，程序照常启动），但不从文件里删掉。环境变量和 `.env.local` 供开发和测试用；窗口、命令行和 MCP 服务用同一条规则。自动找到的 LightCraft 要用户在设置页上确认、写进设置之后才使用（LC-R2），ffmpeg 和照片根目录不用确认。

| 变量 | 含义 |
|---|---|
| `LAPSE_FOOTAGE_FUJI_SUNSET` | Sunset 的 RAW 文件夹 |
| `LAPSE_FOOTAGE_SKYTREE_SUNRISE` | Dawn 的 RAW 文件夹 |
| `LAPSE_FOOTAGE_FUJI_MOONSET` | Moonset 的 RAW 文件夹 |
| `LAPSE_LIGHTCRAFT_CLI` | `lightcraft-cli.exe` 的路径 |
| `LAPSE_LIGHTCRAFT_APP` | `lightcraft.exe` 的路径 |
| `LAPSE_FFMPEG` | `ffmpeg` 的路径；可选，未设置时的查找顺序见 EXP-R9 |
| `LAPSE_PHOTOS_DIR` | 文件夹屏的根目录：平时放照片的那个文件夹；可选，未设置时用用户的“图片”文件夹（UI-R21） |

仓库里提交一份 `.env.example`，列出变量名，值留空。

## 2. 三组素材

| 素材 | 帧数 | 拍摄 | 验收什么 |
|---|---|---|---|
| Sunset | 1045，间隔 1 秒 | 索尼 A7M5，光圈优先 | 长序列和性能；"不该修的不修"：不报告乱帧、level 修正量很小、不触发视觉去闪；LightCraft 完整出片 |
| Dawn | 302，间隔 3 秒；最后 4 帧异常 | 索尼 A7RM5，光圈优先，ISO 从 3200 降到 200 | 末尾异常帧检测；视觉去闪的触发和修正效果 |
| Moonset | 522：第 0–96 帧试拍，第 97–239、244–521 帧为两段 1 秒间隔的连续延时 | 索尼 A7M5，前段快门优先，后段光圈优先 | 乱帧和断档的检测，以及建议剪辑范围 |

三组都没有真实的曝光台阶（KI-2）。

## 3. 测试子集

带 `footage` 标记的自动测试只用以下 30 帧的子集，渲染时长边不超过 512：

| 素材 | 子集 | 选择理由 |
|---|---|---|
| Sunset | 第 500–529 帧 | 序列中段，平稳 |
| Dawn | 第 268–297 帧 | 包含第 292–295 帧的跳变 |
| Moonset | 第 230–259 帧 | 包含第 239/240、243/244 两处断档 |

三组的完整序列用于产出 [人工] 验收视频，以及下面三项例外。这三项的验收写的是整条序列或整个剪辑范围的结果，用 30 帧、512 像素验证不了，所以按各自验收项规定的范围和尺寸运行：

| 验收项 | 范围和尺寸 | 原因 |
|---|---|---|
| VIS-AC6 | Dawn 的整个剪辑范围（0–297），预览长边 960 | 比较的是整条序列去闪前后的最高分；去闪在 960 的预览图上拟合（VIS-R6） |
| WF-AC7 | Dawn 全部帧，1080p | 检查的是全流程命令从打开文件夹到出片 |
| PRJ-AC5 | Sunset 全部 1045 帧 | 检查的是整个素材文件夹没有任何变化 |

这三项耗时较长（几分钟到十几分钟），渲染和测光都可以续跑。

## 4. fixture

2026-11-21 在 Windows 上用 `tools/export_fixtures.py` 从真实素材导出，随骨架一起提交到 `tests/fixtures/`。导出用的是 REA 的旧代码（与 `reference/` 相同）和 LightCraft 0.21.1，不是新代码，所以它们是独立的参考答案：新代码与之比较才有意义。fixture 中不包含任何本机路径，只包含文件名。来源细节见 `tests/fixtures/README.md`。

| 文件 | 内容 |
|---|---|
| `footage/<素材>/frames.csv` | 每帧：`index, file, capture_time`（ISO 8601，含亚秒）`, shutter_s, aperture, iso, program, model, lum_ev` |
| `footage/fuji_sunset/render_bands.csv` | LightCraft 渲染后（VIS-R3 的算法）每帧第 1–7 段的残差和总分；像素占比不足 2% 的段留空 |
| `footage/skytree_sunrise/render_bands.csv` | 同上，未去闪 |
| `footage/skytree_sunrise/render_bands_deflickered.csv` | 同上，去闪之后 |
| `lightcraft/*.json` | LightCraft 的录制输出（LC-R9） |
| `lightcraft/camera_defaults_<素材>.json` | 该素材第一帧的相机默认，即 TR-R3 的基础参数（Sunset、Dawn） |

`<素材>` 分别为 `fuji_sunset`、`skytree_sunrise`、`fuji_moonset`。

- **FT-R1**　依赖 fixture 的测试（SEQ-AC1–AC3、TR-AC3–AC5、VIS-AC1–AC2）不带 `footage` 标记，在 WSL 和 CI 里都能运行。
- **FT-R2**　重新导出 fixture 时，在提交说明里写明原因，以及与上一版相比有哪些数值发生了变化。

## 5. 验收票

- **FT-AC1** [人工]　三组素材用 LightCraft（加上需要时的视觉去闪）完整出片：Sunset 4K，Dawn（剪辑到 0–297）1080p，Moonset（剪辑到 244–521）1080p。所有者看过并认可这一项之后，才能开 NP-R4 的票。
- **FT-AC2** [自动]　FT-AC1 和 EXP-AC6 的出片逻辑已在 `tools/review.py` 注册，并有只打印计划的模式：Sunset 4K 全段，Dawn 0–297、1080p，Moonset 244–521、1080p；用合成帧和替身渲染运行时，输出满足 EXP-AC1 的格式检查，并给出渲染耗时和中间帧占用空间两项数据。
