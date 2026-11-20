# 12 LightCraft 接口

参考代码：`reference/lightcraft.py`（已用 18 帧和 1045 帧实测打通的版本）。

## 1. 已确认的事实（LightCraft 0.21.1）

- 安装后有两个程序：`lightcraft.exe`（图形界面）和 `lightcraft-cli.exe`（命令行）。
- `lightcraft.exe [--library 目录] 文件…`：用指定的资料库打开，并导入这些文件。
- `lightcraft-cli render 输入 -o 输出 --settings 参数.json --size 长边 --quality 质量`：按一份调色参数渲染一帧。不会在 RAW 旁边写任何文件。
- `lightcraft-cli run --library 目录 命令…`：不开界面执行引擎命令，每行输出一个 JSON 结果。用到的命令：
  - `catalog.query`：列出照片的编号、文件名（`fileName`）和拍摄时间，不含完整路径；
  - `develop.get {id}`：取一张照片的调色参数；
  - `library.import {paths, mode: "add"}`：add 模式只引用原文件，不复制。
- 图形界面还提供一个控制通道（`--control 端口`），v1 不使用。
- "原相机"白平衡在无界面模式下只给出占位值（6500 / 0）。需要通过试渲染反推真实的色温和色调（参考代码 `asshot` 部分）。
- 2026-11-21 验证：在临时资料库里以 add 模式导入富士山日落的两张 ARW，用 `develop.set` 改参数之后，素材文件夹的文件列表和修改时间都没有变化。导入结果里的 `"sidecars": 2` 不代表写了侧车文件。

## 2. 需求

- **LC-R1　版本锁定。** 启动时用 `lightcraft-cli --version` 检查版本。不是 0.21.1 时显示警告，但仍允许继续。
- **LC-R2　路径配置。** 两个程序的路径来自 `LAPSE_LIGHTCRAFT_CLI` 和 `LAPSE_LIGHTCRAFT_APP`（见 92-footage.md）。未配置时，与 LightCraft 相关的步骤显示"未配置"，其余步骤照常可用。
- **LC-R3　项目专用资料库。** 每个项目在自己的目录里有一个 LightCraft 资料库（PRJ-R2），所有调用都显式传入 `--library`，不使用用户平时的资料库。
- **LC-R4　在 LightCraft 中编辑（步骤 3）。** 把剪辑范围内的关键帧以 add 模式导入项目资料库，然后启动 `lightcraft.exe --library 项目资料库 关键帧文件…`。
- **LC-R5　读回（步骤 4 的第一部分）。** 用 `catalog.query` 按文件名（`fileName`）找到每个关键帧的编号（项目资料库只含一个素材文件夹的照片，文件名唯一；如果出现重名，明确报错），再用 `develop.get` 取出调色参数。和上一次读回的结果比较，有变化就触发 WF-R3 中的过期。
- **LC-R6　原相机白平衡。** 关键帧的白平衡是"原相机"时，先用试渲染求出等效的色温和色调，再参与插值。求得的值按文件缓存。
- **LC-R7　逐帧渲染。** 每帧写一份参数 JSON（PRJ-R2 的 `settings/`），调用 `render`，用 4 个并行任务。可以续跑：已存在且参数没变的帧跳过。可以取消。
- **LC-R8　输出格式检查。** 读回和渲染时只接受已知的 JSON 结构。遇到不认识的字段结构，明确报错并指出是哪条命令、哪个字段，不能猜。
- **LC-R9　录制数据。** 在 Windows 上把真实的 LightCraft 输出录下来，存到 `tests/fixtures/lightcraft/`，包括：
  - `--version` 的输出；
  - `catalog.query` 的输出；
  - 至少两张照片的 `develop.get` 输出，其中一张的白平衡是"原相机"；
  - `develop.controls` 的输出。

  没有 `lightcraft` 标记的测试只使用这些录制数据。升级 LightCraft 时重新录制，并对比差异。
- **LC-R10　不写素材文件夹。** 所有输出都写进项目目录，并经过 PRJ-R5 的写入检查。

## 3. 验收

- **LC-AC1** [自动]　用录制数据：读回能按文件名找到关键帧，并解析出曝光、对比度、白平衡等参数。
- **LC-AC2** [自动]　把录制数据里的某个字段改成未知结构，读回明确报错，并指出命令和字段。
- **LC-AC3** [自动]　版本不是 0.21.1 时给出警告；未配置 LightCraft 时，与之相关的步骤显示"未配置"，不抛异常。
- **LC-AC4** [lightcraft]　在临时资料库里导入一帧 ARW，调用 `develop.get`、渲染一张 512 像素的 JPEG。之后素材文件夹的文件列表和修改时间都没有变化。
- **LC-AC5** [lightcraft]　原相机白平衡反推：对 DSC00180（富士山日落），求出的色温在 6533 K ± 100 K 以内。
- **LC-AC6** [人工]　在富士山日落项目里点"在 LightCraft 中编辑"，LightCraft 打开的是项目资料库，里面恰好是这几个关键帧。调色之后点"读回并过渡"，Lapse 显示读到的参数变化。
