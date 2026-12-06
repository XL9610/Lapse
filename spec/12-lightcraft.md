# 12 LightCraft 接口

参考代码：`reference/lightcraft.py`（已用 18 帧和 1045 帧实测打通的版本）。

## 1. 已确认的事实（LightCraft 0.21.1）

- 安装后有两个程序：`lightcraft.exe`（图形界面）和 `lightcraft-cli.exe`（命令行）。
- `lightcraft.exe [--library 目录] 文件…`：用指定的资料库打开，并导入这些文件。
- `lightcraft-cli render 输入 -o 输出 --settings 参数.json --size 长边 --quality 质量`：按一份调色参数渲染一帧。不会在 RAW 旁边写任何文件，但会**读取** RAW 旁边的 XMP（见下面的 sidecar 一节）。`render` 直接读 RAW 文件和参数文件，不经过资料库，没有 `--library` 选项；0.21.1 的帮助里它的选项只有 `--set`、`--settings`、`--preset`、`--size`、`--quality`、`--opt`（2026-11-24 核对）。
- `lightcraft-cli run --library 目录 命令…`：不开界面执行引擎命令，每行输出一个 JSON 结果。用到的命令：
  - `catalog.query`：列出照片的编号、文件名（`fileName`）和拍摄时间，不含完整路径；
  - `develop.get {id}`：取一张照片的调色参数；
  - `library.import {paths, mode: "add"}`：add 模式只引用原文件，不复制。
- 图形界面还提供一个控制通道（`--control 端口`），v1 不使用。
- "原相机"白平衡在无界面模式下只给出占位值（6500 / 0）。需要通过试渲染反推真实的色温和色调（参考代码 `asshot` 部分）。
- 2026-11-21 验证：在临时资料库里以 add 模式导入 Sunset 的两张 ARW，用 `develop.set` 改参数之后，素材文件夹的文件列表和修改时间都没有变化。

### 1.1 XMP sidecar（2026-11-21 验证）

- **导入结果里的 `"sidecars"` 计数。** 它不代表写了文件，也不等于读到的 XMP 个数：Sunset 文件夹里一个 XMP 都没有，导入两张照片照样报 `"sidecars": 2`。确切含义没有文档说明。
- **导入会把已有 XMP 里的调色带进资料库。** Dawn 文件夹里每帧都有一个 LRTimelapse/Lightroom 写的 XMP（`crs:`）。以 add 模式导入 DSC02764 后，`develop.get` 读到的不是相机默认，而是 XMP 里的值，包括：
  - 曝光 −0.41、对比度 20、阴影 27、饱和度 7、锐化 25；
  - 9 个名为 `LRT Mask …` 和 `#LRT internal use (HG / Deflicker / Global)` 的蒙版。

  映射不了的字段会出现在导入结果的 `warnings` 里（`code: "unmappedXmp"`）。
- **导入没有开关。** `library.import` 没有忽略 sidecar 的参数。
- **`develop.reset {ids}` 能清掉带进来的调色。** 导入后执行它，`develop.get` 的结果和没有 XMP 的照片的相机默认完全一致：曝光 0，没有蒙版。白平衡仍是"原相机"模式，但数字可能不是 6500/0 这个占位值（Dawn 读到 4695/11）。
- **`render` 也读 sidecar。** 不带参数时，DSC02764 默认渲染的平均亮度是 −1.80 EV，只加 `--set light.exposure=0` 就变成 −1.54 EV：XMP 里的曝光被用上了。部分参数会合并在 sidecar 之上。
- **完整参数可以盖掉 sidecar。** 传入完整的 `develop.get` 结构时，渲染结果和资料库里 reset 后导出的图一致（平均像素差 0.33/255，属于 JPEG 噪声）。参考代码每帧都传完整结构，所以 Dawn 的历史渲染没有被 XMP 影响，KI-1 的结论不变。
- **自动回写 XMP。**
  - 资料库有 `library.xmpPreferences {autoWrite}` 开关，新建资料库默认是 `false`；
  - `photo.saveMetadataToFile` 会在原片旁边写 XMP。
  - 2026-11-24 用拷到临时目录的 DSC00180 实测：`autoWrite` 为 `false` 时，导入后用 `develop.set` 改曝光，照片旁边不出现 XMP；为 `true` 时立刻多出一个 `.xmp`。开关存在资料库里，换一次运行重新打开同一个资料库仍然生效。只测了命令行，图形界面里调色是否同样遵守，由 LC-AC6 检查。
  - 2026-11-30 实测星级（#168）：临时资料库，`autoWrite` 为 `false` 并读回确认，三张照片的拷贝（两张带 XMP，星级 4 和 0；一张没有 XMP）。`photo.rate {rating: 4, ids: [...]}` 成功，返回 `{"changed": 3}`，`catalog.query` 的 `rating` 三张都是 4；执行后照片文件夹的文件列表、大小、修改时间和 XMP 内容全部不变，没有新增 XMP。`photo.rate {rating: 0}` 可以清零，同样不动文件。之后执行 `develop.reset` 星级保留。导入时 XMP 里的星级会被带进资料库。
- **相机默认和出厂默认不同。** 无 XMP 的 RAW 导入后（即相机默认），和演示资料库 reset 后的出厂默认比，有以下差别：锐化 40 对 0，彩色降噪 25 对 0，镜头校正开对关，`nr_outliers` 为 true。
- **结构上的两处差别**（LC-R8 解析时要接受）：
  - 导入结果可能带 `warnings` 字段（`cameraProfile`、`unmappedXmp`）；
  - `wb` 可能带 `scale` 字段。

## 2. 需求

- **LC-R1　版本锁定。** 启动时用 `lightcraft-cli --version` 检查版本。不是 0.21.1 时显示警告，但仍允许继续。
- **LC-R2　路径配置。** 两个程序的路径来自 `LAPSE_LIGHTCRAFT_CLI` 和 `LAPSE_LIGHTCRAFT_APP`（见 92-footage.md）。未配置时，与 LightCraft 相关的步骤显示"未配置"，其余步骤照常可用。
- **LC-R3　项目专用资料库。** 每个项目在自己的目录里有一个 LightCraft 资料库（PRJ-R2，默认即 `<照片文件夹>/.lapse/lightcraft-library/`），所有 `run` 调用都显式传入 `--library`，不使用用户平时的资料库。`render` 不经过资料库，不带 `--library`（§1）。
- **LC-R4　LightCraft 编辑（步骤 3）。** 把剪辑范围内的关键帧以 add 模式导入项目资料库，然后启动 `lightcraft.exe --library 项目资料库 关键帧文件…`。
- **LC-R5　读回（步骤 4 的第一部分）。** 用 `catalog.query` 按文件名（`fileName`）找到每个关键帧的编号（项目资料库只含一个素材文件夹的照片，文件名唯一；如果出现重名，明确报错），再用 `develop.get` 取出调色参数。和上一次读回的结果比较，有变化就触发 WF-R3 中的过期。
- **LC-R6　原相机白平衡。**（2026-12-04 改，#256）关键帧的白平衡是"原相机"时，等效的色温和色调直接取 LightCraft 读回里给出的值（`develop.get` 的 `wb.temp`、`wb.tint`，有 `wb.scale` 时一并保留），再参与插值；不做试渲染，不写 `wb_cache.json`。依据是 LightCraft 0.21.1 的源码：相机有实测色彩矩阵时（如 ILCE-7RM5）白平衡是绝对色温，读回给出这张照片真实的原相机值（Dawn 是 4695 / 11）；没有时（如 ILCE-7M5）白平衡是相对刻度，6500 / 0 就表示原相机，custom 的色温和色调是叠在每张照片自己的相机白平衡上的。以前的做法是用试渲染反推，画面大面积过曝时会求偏（Dawn 求出过 3094 和 19959）。相对刻度下相机白平衡在序列中途变化时成片会跳色，见 KI-20。
- **LC-R7　逐帧渲染。** 每帧写一份参数 JSON（PRJ-R2 的 `settings/`），调用 `render`，用 4 个并行任务。参数 JSON 必须是完整的 `develop.get` 结构，不能只写部分字段；否则 RAW 旁边 XMP 里的调色会混进来（§1.1）。可以续跑：已存在且参数没变的帧跳过。可以取消。
- **LC-R8　输出格式检查。** 读回和渲染时只接受已知的 JSON 结构。遇到不认识的字段结构，明确报错并指出是哪条命令、哪个字段，不能猜。
- **LC-R9　录制数据。** 在 Windows 上把真实的 LightCraft 输出录下来，存到 `tests/fixtures/lightcraft/`，包括：
  - `--version` 的输出；
  - `catalog.query` 的输出；
  - 至少两张照片的 `develop.get` 输出，其中一张的白平衡是"原相机"；
  - `develop.controls` 的输出；
  - Sunset 和 Dawn 各自第一帧的相机默认（TR-R3）。

  没有 `lightcraft` 标记的测试只使用这些录制数据。升级 LightCraft 时重新录制，并对比差异。
- **LC-R10　不写素材文件夹。** 所有输出都写进项目目录，并经过 PRJ-R5 的写入检查。
- **LC-R11　忽略已有的 XMP。** 每次 `library.import` 之后，立即对结果里 `imported` 列出的编号执行 `develop.reset`。`duplicates` 里的照片不 reset，因为它们带着用户已经调好的参数。如果导入结果里有 `unmappedXmp` 警告，或者素材文件夹里有 `.xmp` 文件，就在加载摘要里提示"素材文件夹里有 N 个 XMP，已忽略"。
- **LC-R12　关闭 XMP 回写。** 新建项目资料库时，执行 `library.xmpPreferences {autoWrite: false}` 并读回确认。如果确认失败，就不使用这个资料库。Lapse 不调用 `photo.saveMetadataToFile`，也不调用其他会写 sidecar 的命令。
- **LC-R13　关键帧打 4 星。** 步骤 3 把关键帧导入项目资料库之后，对当前剪辑范围内全部关键帧的编号执行一次 `photo.rate {rating: 4}`，`imported` 和 `duplicates` 里的都算（`duplicates` 只打星，不 reset，同 LC-R11）；所有者打开 LightCraft 时关键帧一眼可认。资料库里已有、但现在不再是关键帧的照片（在步骤 2 里被取消的），执行 `photo.rate {rating: 0}` 清零，使带 4 星的恰好是当前的关键帧。星级只存在项目资料库里，不写 XMP（LC-R12），照片文件夹不变。XMP 带进来的旧星级不专门处理：是关键帧的会被改成 4，不是关键帧的照片不会被导入。读回（LC-R5）不读星级。
- **LC-R14　相机白平衡跳变的提示。**（2026-12-06，KI-20，#256）LightCraft 对没有实测色彩矩阵的相机用相对白平衡：同一组色温和色调渲染出来的颜色跟着每张照片自己的相机白平衡走。拍摄时相机白平衡变了，成片就在那里跳色。Lapse 在步骤 4 检查并说明，只提示，不改任何渲染参数，不影响步骤状态。
  1. 只在相对刻度下检查：步骤 4 读回之后，剪辑范围内有任何一个关键帧的读回白平衡不是绝对色温刻度（`wb.scale` 不是 `kelvin`）时才检查；全部是 `kelvin` 时不检查；
  2. 检测是纯函数：输入剪辑范围内每一帧的相机白平衡系数（SEQ-R14），每帧取 `c = log2(R 乘数 / B 乘数)`。每一帧和它前面最近一个有记录的帧比较，`|Δc| > 0.03` 记为一处跳变，位置是后一帧。缺失的帧跳过。门槛的依据是 2026-12-05 的实测：Sunset 全程相邻帧最多差 0.0014，Dawn 全程不变；Moonset 剪辑范围里成片上看得出的一跳是 0.137，另有 0.049 和 0.020 各一次，其余都是 0.002 以内的抖动；
  3. 有跳变时，`lapse run` 的文字输出在步骤 4 之后打印一行：`相机白平衡在剪辑范围内变了 N 处（第 A 帧 文件名、第 B 帧 文件名…），成片在这些位置可能跳色。LightCraft 对这台相机用的是相对白平衡；拍摄时把白平衡固定可以避免。`帧号是序列里的帧号（和表格一致）；多于 5 处时写前 5 处和总数；
  4. `--json` 的 summary 里有 `wb_jumps`：检查过时是一个列表，每项为 `{"frame": 帧号, "file": 文件名, "delta": Δc}`，没有跳变时是空列表；没有检查（绝对刻度、步骤 4 没有执行、没有记录）时为 null。MCP 的 `status` 有同名字段，规则和 `photos_changed` 相同（WF-R7）。`run_headless` 的结果里带同一个列表，供界面使用（界面怎么显示由 UI 规格决定）；
  5. 相对刻度但项目里没有相机白平衡记录（老项目）时不检查，文字输出打印一行：`这个项目没有相机白平衡记录，无法检查跳色；加 --remeter 重新测光后可以检查。`

## 3. 验收

- **LC-AC1** [自动]　用录制数据：读回能按文件名找到关键帧，并解析出曝光、对比度、白平衡等参数。
- **LC-AC2** [自动]　把录制数据里的某个字段改成未知结构，读回明确报错，并指出命令和字段。
- **LC-AC3** [自动]　版本不是 0.21.1 时给出警告；未配置 LightCraft 时，与之相关的步骤显示"未配置"，不抛异常。
- **LC-AC4** [lightcraft]　在临时资料库里导入一帧 ARW，调用 `develop.get`、渲染一张 512 像素的 JPEG。之后素材文件夹的文件列表和修改时间都没有变化。
- **LC-AC5** [lightcraft]　原相机白平衡（LC-R6）：三组素材各取首、尾两个建议关键帧，每张用 `render` 渲染两次（480 px）：一次白平衡为 asShot，一次为 custom 加读回给出的色温和色调，其余参数相同。在两张图都没有过曝的像素上统计线性光的平均 R/G、B/G，每张两次渲染的 log2(R/G)、log2(B/G) 之差都小于 0.01。Dawn 0–297 全自动出片时，两个原相机关键帧的色温、色调相同，`frames.csv` 里整段色温不变。
- **LC-AC6** [人工]　在 Sunset 项目里点"LightCraft 编辑"，LightCraft 打开的是项目资料库，里面恰好是这几个关键帧。调色之后点"读回并过渡"，Lapse 显示读到的参数变化。在 LightCraft 界面里调完色之后，素材文件夹里没有新增 `.xmp`，已有的 XMP 没有被改动；`.lapse` 之外的文件列表和修改时间都没有变化。 2026-11-30 实测（主分支 f127b23，Sunset）：前三项通过（资料库在 `.lapse\lightcraft-library`，里面恰好是三张关键帧；调色后照片文件夹没有新增或改动的 XMP；`.lapse` 之外的文件列表和修改时间不变）；“读回并过渡”不通过：界面里先做步骤 3 再做步骤 4，第一帧是关键帧时步骤 4 必然失败（#204），修好后重做。 同日在 PR #210（d860434）上用同一个已踩到缺陷的项目重做：所有者在真窗口里点步骤 4 成功，读回显示 `DSC00001.ARW` 有 10 项变化；`base.json` 建出，内容和夹具 `camera_defaults_fuji_sunset.json` 的 `result` 相同；三张关键帧的 `develop.get` 和 `catalog.query` 前后逐字节相同，调色还在；`lightcraft-base-tmp` 和它的 `.sqlite`、`-wal` 都没有留下；`.lapse` 之外没有变化，没有新增 XMP。LightCraft 开着项目资料库时点步骤 4：43 秒后提示“LightCraft 没有完成操作”，没有写 `base.json`，没有残留；关掉 LightCraft 再点一次成功。全新项目（Dawn，302 帧，界面里步骤 1 后手动加 3 个关键帧）：步骤 3 先建出 `base.json`，没有留下 `lightcraft-base-tmp`，资料库里恰好是这 3 张；调色后步骤 4 成功，没有“首帧已在图库中”，`frames.csv` 302 行，关键帧处等于调色值，302 个 XMP 没有被改。这一遍的步骤 2 是用命令行补的：只用界面时步骤 4 被“需要先执行步骤 2 关键帧”拦住，和 #204 无关，见 #218。
- **LC-AC7** [自动]　用替身 CLI：导入后只对 `imported` 里的编号调用 `develop.reset`，`duplicates` 里的不调用；导入结果带 `warnings` 时能正常解析，并在摘要里给出提示。
- **LC-AC8** [lightcraft]　Dawn DSC02764：
  - 在临时资料库里按 LC-R11 导入后，`develop.get` 的曝光为 0、没有蒙版；
  - 新资料库按 LC-R12 设置后，`autoWrite` 读回为 `false`；
  - 素材文件夹的文件列表和修改时间都没有变化，302 个 XMP 都没有被改动。
- **LC-AC9** [人工]　用 Dawn 建项目，点"LightCraft 编辑"。LightCraft 里的关键帧显示相机默认，没有 `LRT Mask` 蒙版，也没有 −0.41 的曝光。 2026-11-30 实测（主分支 f127b23）：通过。三张关键帧的 XMP 里带着旧调色（曝光 −0.41、−0.40、−0.40，每个文件 6 处 `LRT Mask`），导入后都被清掉，LightCraft 里是相机默认；照片文件夹没有新增或改动的 XMP，`.lapse` 之外的文件不变。其中 `DSC02764.ARW` 带 4 星，来自它的 XMP，`develop.reset` 不清星级（见 #168）。
- **LC-AC10** [人工]　资料库放在照片文件夹的 `.lapse` 里时（PRJ-R1），在 Windows 上实测一次：用 Dawn 载入、加关键帧、点“在 LightCraft 中打开”。LightCraft 里只有这几个关键帧的 ARW，没有把 `.lapse` 里的浏览图、预览图和中间帧 JPEG 当成照片扫进去；关掉之后，`.lapse` 之外的文件列表和修改时间没有变化。结果记在 build.md 里；LightCraft 会扫进去的话停下来报告，不自己绕过。 2026-11-29 实测（PR #165，提交 8be2b3c）：通过。`.lapse` 里有 302 张浏览图、5 张预览图、5 张中间帧，LightCraft 一张都没扫，资料库里只有剪辑范围内的 2 张关键帧 ARW（第 3 个关键帧是第 301 帧，在剪辑范围 0–297 之外，按 LC-R4 不导入）；`.lapse` 之外的文件列表和修改时间没有变化；`.lapse` 在资源管理器里是隐藏的。
- **LC-AC10** [自动]　用替身 CLI 检查 LC-R7：写出的参数 JSON 包含 `develop.get` 录制数据里的全部顶层字段；同时进行的渲染不超过 4 个；已存在且参数没变的帧被跳过，参数变了的帧重新渲染；取消之后不再开始新的帧。
- **LC-AC11** [自动]　用替身 CLI 检查 LC-R3 和 LC-R4：每一次 `run` 调用都带 `--library 项目资料库`，从不省略；`render` 调用不带 `--library`；只有剪辑范围内的关键帧被以 add 模式导入，然后用这些文件启动 `lightcraft.exe`；参数全部以列表传入，文件名里有空格、引号或非 ASCII 字符时命令不变形；未配置 LightCraft 时返回"未配置"，不调用任何程序。
- **LC-AC12** [自动]　LC-R6：读回里白平衡是 asShot、色温 4695、色调 11、scale 为 kelvin 的关键帧，参与插值的值是 4695 / 11，写出的每帧参数里 scale 仍是 kelvin；读回是 asShot、6500 / 0 的关键帧用 6500 / 0。两种情况都不调用渲染，项目文件夹里不出现 `wb_cache.json`；已有的 `wb_cache.json` 不读、不删。
- **LC-AC13** [自动]　用替身 CLI 检查步骤 3、4 的衔接：读回结果与上一次相比有变化时，步骤 4、5、6 变为过期，并列出哪些关键帧的哪些参数变了；没有变化时不变为过期。
- **LC-AC14** [自动]　用替身 CLI 检查 LC-R13：步骤 3 之后，对 `imported` 和 `duplicates` 里的关键帧编号各有一次 `photo.rate`，星级 4，其中 `duplicates` 的编号没有被 `develop.reset`；把一个已导入的关键帧取消后再走步骤 3，它的编号收到 `rating: 0`，其余关键帧仍是 4；`photo.rate` 的调用带 `--library 项目资料库`，没有任何调用会写 XMP；`photo.rate` 失败时步骤 3 照常打开 LightCraft，并提示星级没有标上（打星不是调色的前提）。
- **LC-AC15** [lightcraft]　在临时资料库里导入两张 ARW 的拷贝，按 LC-R13 打星：`catalog.query` 的 `rating` 是 4；清零后是 0；照片旁边没有新增或改动的 XMP。 2026-11-30 实测（PR #220 35ad3c0，LightCraft 0.21.1，`tools/review.py LC-AC15`）：通过，打 4 后两张都读到 4，清零后都是 0，照片文件夹没有变化。
- **LC-AC16** [自动]　LC-R14 的纯函数：系数全程不变的序列没有跳变；相邻帧 `c` 最多差 0.0014 的序列没有跳变；在第 17、214、236 帧处 `c` 分别变化 −0.1368、+0.0199、−0.0489、其余各帧抖动不超过 0.002 的 278 帧序列，报告第 17 和第 236 帧两处，`delta` 等于这两个值；跳变前一帧缺失时和更前面有记录的帧比较，仍报告一处；少于 2 帧有记录时没有跳变。
- **LC-AC17** [自动]　用替身 CLI 和替身解码器检查 LC-R14：读回的白平衡没有 `scale: kelvin`、替身解码器在剪辑范围内给出一处超过门槛的变化时，步骤 4 之后的文字输出有那一行并带帧号和文件名，`--json` summary 的 `wb_jumps` 和 MCP `status` 的 `wb_jumps` 是同一个列表；同样的照片，读回的白平衡带 `scale: kelvin` 时没有这一行，`wb_jumps` 为 null；相对刻度而没有变化时为空列表、没有这一行；删掉 `cache/camera_wb.npy` 后从步骤 4 运行，打印“没有相机白平衡记录”那一行，`wb_jumps` 为 null，加 `--remeter` 从步骤 1 运行后报告恢复。有没有跳变，写出的每帧参数和 `frames.csv` 都逐字节相同。
- **LC-AC18** [lightcraft]　Moonset，用 `--project` 指向临时文件夹新建项目，运行步骤 1–4（建议范围 244–521）：文字输出报告 2 处，第 261 帧和第 480 帧；`--json` summary 的 `wb_jumps` 两项的 `delta` 约为 −0.137 和 −0.049。
