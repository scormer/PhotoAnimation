# BeatFrame：AI 照片配乐视频工作室（POC / MVP）

[English](README.md) | **简体中文** | [日本語](README.ja.md) | [Español](README.es.md) | [Français](README.fr.md)

> 本文译自英文版 [README.md](README.md)，可能略有滞后；如有出入，以英文版为准。

BeatFrame 可以把一组照片和一首歌曲制作成卡点同步的幻灯片视频。它会分析歌曲的节拍、段落和能量，
识别每张照片中的人脸和主体，并根据音乐规划剪辑点、Ken Burns 平移/缩放运动和转场效果。之后你可以在
桌面工作室中精细调整一切，并导出 MP4 或可编辑的 DaVinci Resolve 时间线。

一切都在你的电脑上本地运行（Windows 10/11），无需账号或云服务。

- [功能](#features)
- [技术特性](#technical-features)
- [环境要求与安装](#requirements-and-installation)
- [使用桌面工作室](#using-the-desktop-studio)
- [命令行用法（示例命令）](#command-line-usage-sample-commands)
- [依赖项](#dependencies)
- [架构](#architecture)
- [开发](#development)
- [许可证](#license)

---

<a id="features"></a>
## 功能

### 音乐分析
- **节拍与强拍检测**：Beat This! 神经网络节拍跟踪器（GPU 或 CPU），librosa 作为后备方案。
- **歌曲结构**：通过重复性识别前奏 / 主歌 / 副歌 / 桥段 / 尾奏（对响度很高、重度母带处理的歌曲同样
  有效）。副歌部分的剪辑节奏更快。
- **能量曲线**：与响度无关的强度（平静 / 中等 / 激烈）决定剪辑密度。
- **节拍模式或流动模式**：没有明显节拍的歌曲（氛围音乐、古典乐）会自动切换为基于乐句的“流动”剪辑。
- **自动裁剪**：跳过歌曲开头和结尾的静音；可选择歌曲的任意片段（至少 5 秒），并带淡出效果。
- **格式**：MP3、WAV、FLAC、M4A，以及 ffmpeg 能解码的任何格式。

### 照片分析
- **人脸检测**：YuNet（ONNX），OpenCV Haar 作为后备方案。
- **主体 / 显著性检测**：BiRefNet-lite 分割（GPU），快速的 OpenCV 谱残差算法作为后备方案。
- **质量评分**：根据清晰度和曝光为照片排序。
- **可选的 VLM 视觉定位**：将照片发送给任何兼容 OpenAI 接口的视觉模型（Ollama、vLLM、Qwen-VL、
  OpenAI、Gemini），获取描述和主体框。
- **格式**：JPG、PNG、HEIC/HEIF、TIFF、WebP、BMP。遵循 EXIF 方向信息，可按拍摄日期排序。

### 自动规划
- **匹配顾问**：检查照片数量是否与歌曲长度匹配，并提供一键修复（裁剪歌曲、放慢 / 加快节奏、去掉
  最弱的照片、全部保留）。
- **剪辑规划器**：在节拍层级（强拍、节拍、重音）上进行动态规划。剪辑点落在强拍上，响亮段落更快，
  平静段落更慢。
- **保护人脸的 Ken Burns 取景**：起始/结束的平移缩放矩形始终让人脸和主体留在画面内，并参照
  muvee Reveal 的手工编辑结果进行了校准。
- **根据音乐选择转场**：根据响度选择叠化或白场过渡，副歌开始处使用闪白。
- **风格**：节奏（自动 / 舒缓 / 均衡 / 动感）、运动（轻微 / 正常 / 强烈）、转场（平滑 / 混合 /
  有力 / 仅硬切），以及用于生成不同变体的随机种子。

### 桌面工作室（编辑）
- **实时 WebGL2 预览**，使用与最终 MP4 相同的着色器渲染。
- **可缩放的音乐时间线**：段落色带、能量条、带节拍网格的波形、时间标尺。用 +/- 或鼠标滚轮缩放，
  用 Shift+滚轮或概览滚动条滚动。
- **滚动剪辑**：拖动两张照片之间的剪辑点，它会吸附到节拍上（按住 Alt 可自由移动）。
- **起始/结束运动编辑器**：拖动并调整每张照片的起始和结束画框，互换它们，循环切换 AI 建议，
  选择缓动方式（线性 / 缓入 / 缓出 / 缓入缓出），或将照片设为 Auto（自动）、Manual（手动）或
  No motion（无运动）。包含胶片条和 ←/→ 导航。
- **每张照片的转场**：11 种类型（硬切、叠化、黑场过渡、白场过渡、闪白、左/右擦除、左/右推移、
  穿越缩放、光圈），可调节时长，支持“Auto”（根据音乐）和“应用到全部”。
- **照片箱**：添加、删除、拖动排序照片，或按日期、文件名、随机排列。视频会自动重新剪辑，你的编辑
  会跟随对应的照片。
- **拖放**：从资源管理器把照片或文件夹拖到两张照片之间，即可插入到该位置。只分析新照片。
- **更换歌曲**：选择另一首歌曲，或把它拖到窗口上。视频会重新剪辑，无需重新分析照片，已锁定的编辑会保留。
- **歌曲范围**：选择使用歌曲的哪一部分。
- **输出格式**：16:9（1920×1080）、9:16 竖屏（1080×1920）、1:1（1080×1080）、
  4:5（1080×1350），或通过命令行指定自定义尺寸。
- **Algorithms & AI 面板**：实时切换任意算法或 AI 模型（参见[架构](#architecture)）。
- 每次编辑都支持**撤销 / 重做**。
- **保存 / 打开项目**（Ctrl+S、Ctrl+Shift+S、Ctrl+O）：一个 `MyTrip.beatframe` 文件（zip 格式）
  包含时间线和所有编辑、歌曲和照片的分析结果以及撤销历史，重新打开时无需重新分析。照片和歌曲以
  链接方式引用而非复制；如果移动后的文件与项目文件放在一起，会被自动重新找到。

### 导出
- **MP4（H.264 + AAC）**：通过 OpenGL 在 GPU 上以 2× 超采样渲染，在可用时使用 NVIDIA NVENC、
  AMD AMF 或 Intel Quick Sync 编码，否则使用 CPU x264。在后台运行并显示进度，你可以继续编辑。
- **DaVinci Resolve**：可编辑的 FCPXML 时间线（路径 A1：Dynamic Zoom 平移矩形，或路径 A2：
  关键帧 Transform），或精确烘焙的 ProRes 422 HQ 片段加时间线。Resolve 无法还原的转场只会烘焙到
  MP4 中。
- **同步审核**：检查渲染出的 MP4 的画面剪辑点是否与规划的节拍一致。

---

<a id="technical-features"></a>
## 技术特性

### GPU / CPU 自动检测
引擎在启动时（在后台）检测一次硬件并缓存结果：
- **显卡**：从 Windows 获取（NVIDIA / AMD / Intel）。“Microsoft Basic Display”或远程桌面等软件
  适配器不算作 GPU。
- **CUDA**：PyTorch 能否使用 NVIDIA GPU。
- **ONNX Runtime**：可用的执行提供程序（CUDA、CPU）。
- **硬件视频编码器**：NVENC、AMF 和 Quick Sync 都会用导出时的完全相同参数实际编码一帧来测试。
  仅仅编译进 ffmpeg 是不够的，因为大多数 Windows 版 ffmpeg 无论你有什么 GPU 都包含这三种编码器。

检测结果以徽章形式显示在启动界面和 Algorithms & AI 面板中（鼠标悬停查看详情），并通过
`GET /api/health` 报告。如果有 NVIDIA GPU 但未安装 GPU AI 软件包，徽章会显示确切的安装命令。

### `auto` 引擎配置（默认）
| 检测结果 | 配置 | AI 模型 | 渲染 |
|---|---|---|---|
| NVIDIA GPU 且已安装 CUDA 软件包 | `full_gpu` | Beat This! + BiRefNet 在 GPU 上运行 | 2× 超采样 |
| 未安装上述软件包的 NVIDIA GPU、AMD、Intel 或无 GPU | `lite_cpu` | CPU 模型（如已安装则在 CPU 上运行 Beat This!，OpenCV 显著性检测） | 1× |

你随时可以手动选择 `full_gpu`、`lite_cpu` 或 `fast_dev`（在界面中或使用 `--profile`）。
经实测，DirectML（AMD/Intel GPU 上的 AI）对 BiRefNet 模型没有实质加速（每张照片 4.8 秒，
CPU 为 5.0 秒），因此非 NVIDIA GPU 在 CPU 上运行 AI 模型，但仍然使用硬件视频编码。

### 故障切换步骤
| 环节 | 首选 | 后备 | 触发条件 |
|---|---|---|---|
| 视频编码器 | NVIDIA NVENC | AMD AMF → Intel Quick Sync → CPU x264 | 测试编码失败或编码器缺失 |
| 导出中途失败 | 选定的 GPU 编码器 | 重新渲染并用 CPU x264 编码 | GPU 编码中途失败（例如驱动重置） |
| 节拍跟踪 | Beat This! `final0`（CUDA，否则 CPU） | Beat This! `small0` → librosa PLP | 未安装 torch/beat-this 或模型不可用 |
| 主体检测 | BiRefNet-lite（CUDA，否则 CPU ONNX） | OpenCV 谱残差 | 缺少 ONNX Runtime 或权重（权重在后台下载） |
| 人脸检测 | YuNet（通过 OpenCV 运行 ONNX） | OpenCV Haar 级联 | 无法下载模型（离线） |
| ONNX 执行 | CUDA 执行提供程序 | CPU 执行提供程序 | 无法加载 CUDA 库 |
| 节奏 | 卡点剪辑 | 基于乐句的“流动”剪辑 | 歌曲没有明显节拍 |
| 打开项目 | 保存的照片/歌曲路径 | 相对于项目文件的同名文件 | 媒体与项目一起被移动 |

所有后备切换都是自动的。`uv run beatframe plugins` 会显示每个提供程序是否可用及原因
（例如“h264_amf unusable on this machine”）。

### 可靠性与数据安全
- **基于内容寻址的阶段缓存**（`%LOCALAPPDATA%\BeatFrame\cache`，SQLite + JSON）：结果按文件
  哈希、阶段、提供程序、提供程序版本和设置作为键。重新规划会复用分析结果，更换某个算法只会重新运行
  该阶段。
- **原子化保存项目**：先写入临时文件再替换，保存过程中崩溃也不会损坏现有项目。保存时拒绝覆盖非
  BeatFrame 项目的文件。
- **带版本的项目格式**（`beatframe.bundle/1`）：更新的未知版本会被拒绝并给出明确提示；早期版本以
  文件夹形式保存的项目仍可打开。
- **打开时不重新规划**：保存的项目会完全按原样恢复，包括手动编辑和撤销历史。缺失的媒体会被报告但
  不会阻止打开；已被清除的缓存（预览图、解码后的音频）会被重建。
- **经过校验的模型下载**：校验 SHA-256，先下载为 `.part` 文件。
- **保护用户编辑**：锁定的运动、转场和剪辑点在重新规划后保留，并在添加、删除或重新排序照片时跟随
  对应的照片。
- **未保存更改跟踪**：将项目与上次保存的状态比较，撤销回保存状态时“未保存”标记会消失。

### 性能
- **GPU 渲染**：OpenGL（moderngl）以 2× 超采样渲染帧，并直接流式传给 ffmpeg，不产生临时文件。
- **同一套着色器**（`shared/shaders/`）同时用于 WebGL2 预览和导出，预览与 MP4 一致（有一致性测试）。
- **后台导出任务**通过 WebSocket 报告进度；导出期间工作室仍可使用。
- **流畅的时间线**：波形由预先计算的峰值金字塔在 canvas 上绘制，长歌曲缩放也很流畅。
- **剪辑规划**：使用 Numba 编译的动态规划。
- **复用 CUDA 库**：onnxruntime-gpu 使用 PyTorch 自带的 CUDA/cuDNN 库，无需另外安装 CUDA Toolkit。

### 模块化与许可
- **插件注册表**：每个算法/模型都是某个槽位中的提供程序，带有有序的后备链；可以在界面中或用
  `--override` 实时替换。
- **许可证门控**：默认的 `permissive` 配置只允许宽松许可证（MIT、Apache、BSD、ISC、LGPL）的提供
  程序。`personal` 允许所有提供程序。ffmpeg 的 x264 被允许，因为它作为你自行安装的独立程序运行；
  它不属于 BeatFrame，也不影响你视频的许可。
- **以 Schema 为契约**：各阶段之间只交换 Pydantic v2 文档，界面类型与之一一对应。

---

<a id="requirements-and-installation"></a>
## 环境要求与安装

<a id="what-you-need"></a>
### 所需环境
| 要求 | 说明 |
|---|---|
| Windows 10 或 11 | 未在 Linux/macOS 上测试。 |
| [uv](https://docs.astral.sh/uv/) | Python 包管理器，会自动安装 Python 3.12。`winget install astral-sh.uv` |
| [Node.js](https://nodejs.org/) 18+ | 用于构建工作室界面。`winget install OpenJS.NodeJS.LTS` |
| `PATH` 中的 ffmpeg | 音频解码和 MP4 编码。`winget install Gyan.FFmpeg`，然后打开新的终端。 |
| 支持 OpenGL 3.3 的显卡驱动 | 任意 Intel / AMD / NVIDIA GPU，用于渲染。 |
| Microsoft Edge WebView2 | 桌面窗口所需，Windows 11 已内置。 |
| NVIDIA GPU（可选） | 在 GPU 上运行 AI 模型（CUDA），任意较新的驱动即可。 |

### 安装
在仓库根目录下执行：
```powershell
# 1. Python 引擎
cd engine
uv sync --extra dev                                   # 核心引擎 + 测试/检查工具

# 2. 选择一种 AI 选项（推荐；不安装也能使用）：
uv sync --extra dev --extra ai-cuda --extra ai-torch  # NVIDIA GPU：AI 模型在 GPU 上运行（约 3 GB）
uv sync --extra dev --extra ai-onnx --extra ai-torch  # 无 NVIDIA GPU：同样的 AI 模型在 CPU 上运行

# 3. 工作室界面
cd ..\ui
npm install
npm run build                                         # 桌面应用使用 ui/dist
```

AI 模型权重会在首次使用时自动下载（参见[模型](#models)）。如需提前下载：
```powershell
cd engine
uv run beatframe models --download all
```

查看检测结果和可用的算法：
```powershell
uv run beatframe plugins
```

---

<a id="using-the-desktop-studio"></a>
## 使用桌面工作室
```powershell
cd engine
uv run app.py
```
1. 添加照片（文件或整个文件夹）和一首歌曲，选择视频格式，然后点击 **Make It**。
   也可以点击 **Try the demo project**（试用演示项目），或点击 **Open project…** 继续已保存的项目。
2. 观看预览，调整风格（节奏 / 运动 / 转场 / 格式），在时间线上拖动剪辑点，双击照片编辑其起始/结束运动。
3. 随时 **Save**（Ctrl+S）保存为 `.beatframe` 文件。
4. **Export**：渲染 MP4，或导出 DaVinci Resolve 包。

界面开发时，在 `ui/` 中运行 `npm run dev`（Vite，端口 5173），引擎 API 运行在端口 8000。
参见[开发](#development)。

---

<a id="command-line-usage-sample-commands"></a>
## 命令行用法（示例命令）

所有命令都在 `engine/` 目录下运行：

```powershell
# 生成项目 + MP4（自动检测硬件和配置）
uv run beatframe make D:\Photos\Trip D:\Music\song.mp3 --mp4 trip.mp4

# 适用于 Reels/抖音的竖屏视频，动感节奏，有力转场
uv run beatframe make D:\Photos\Trip D:\Music\song.mp3 --aspect 9:16 `
  --pace energetic --transitions punchy --mp4 trip_vertical.mp4

# 30 fps 的方形视频，轻微运动，换一个变体（种子）
uv run beatframe make D:\Photos\Trip D:\Music\song.mp3 --aspect 1:1 --fps 30 `
  --movement subtle --seed 7 --mp4 trip_square.mp4

# 自定义分辨率
uv run beatframe make D:\Photos\Trip D:\Music\song.mp3 --width 2560 --height 1440 --mp4 trip_1440p.mp4

# 同时导出 DaVinci Resolve 包，并将项目 JSON 保存到其他位置
uv run beatframe make D:\Photos\Trip D:\Music\song.mp3 --resolve trip_resolve --project trip.json

# 选择引擎配置：auto（默认）| full_gpu | lite_cpu | fast_dev
uv run beatframe make D:\Photos\Trip D:\Music\song.mp3 --profile lite_cpu --mp4 trip.mp4

# 用 --override slot.path=value 替换任意算法或模型
uv run beatframe make D:\Photos\Trip D:\Music\song.mp3 `
  --override planner.cut_planner.provider=greedy_beat_snap `
  --override output.nle_exporter.provider=fcpxml_a2_transform --resolve trip_resolve_a2

# 强制使用 CPU 编码，或使用更慢、更高质量的 x264
uv run beatframe make D:\Photos\Trip D:\Music\song.mp3 `
  --override output.encoder.provider=ffmpeg_x264 --override output.encoder.crf=16 --mp4 trip_hq.mp4

# 使用本地视觉语言模型（Ollama）生成照片描述/主体
#   （仅当服务器需要密钥时才设置 BEATFRAME_VLM_API_KEY）
uv run beatframe make D:\Photos\Trip D:\Music\song.mp3 `
  --override vision.vlm_grounder.provider=http_vlm `
  --override vision.vlm_grounder.base_url=http://127.0.0.1:11434/v1 `
  --override vision.vlm_grounder.model=qwen3-vl:4b --mp4 trip.mp4

# 在相同输入上 A/B 对比两种配置（剪辑数、节奏、耗时）
uv run beatframe bench D:\Photos\Trip D:\Music\song.mp3 --a full_gpu --b lite_cpu
uv run beatframe bench D:\Photos\Trip D:\Music\song.mp3 `
  --override-b planner.cut_planner.provider=greedy_beat_snap

# 检查渲染出的 MP4 的剪辑点是否落在规划的节拍上
uv run beatframe audit trip.mp4 project.json

# 查看算法、配置和模型
uv run beatframe plugins
uv run beatframe profiles
uv run beatframe models
uv run beatframe models --download birefnet_lite

# 导出项目 JSON Schema（用于界面的 TypeScript 类型）
uv run beatframe schema-export --out project.schema.json
```

`make` 选项：`--project/-o`（项目 JSON，默认 `project.json`）、`--mp4`、`--resolve`、
`--profile/-p`、`--override`（可重复）、`--pace`、`--movement`、`--transitions`、`--fps`
（默认 60）、`--aspect/-a`（16:9、9:16、1:1、4:5）、`--width` + `--height`、`--seed`。

---

<a id="dependencies"></a>
## 依赖项

### 系统工具
ffmpeg、支持 OpenGL 3.3 的显卡驱动以及 WebView2（参见[所需环境](#what-you-need)）。

### Python 库（`engine/pyproject.toml`，由 `uv sync` 安装）
| 领域 | 库 |
|---|---|
| 核心 / Schema | pydantic, pyyaml, numpy, scipy |
| 音频与音乐 | librosa, soundfile, pyloudnorm, numba |
| 图像与视觉 | opencv-python, pillow, pillow-heif, scikit-image, scenedetect |
| 渲染 | moderngl（OpenGL） |
| 导出 | lxml（FCPXML） |
| 应用 / API / 命令行 | fastapi, uvicorn, httpx, pywebview, typer, rich |

可选扩展（`ai-cuda` / `ai-onnx` 二选一）：
| 扩展 | 安装内容 | 用途 |
|---|---|---|
| `ai-cuda` | onnxruntime-gpu（CUDA 12 版本） | 在 NVIDIA GPU 上运行 BiRefNet |
| `ai-onnx` | onnxruntime（CPU） | 在 CPU 上运行 BiRefNet |
| `ai-torch` | torch + torchaudio（Windows 上为 CUDA 12.6 版本）、beat-this、einops、rotary-embedding-torch、soxr | Beat This! 节拍跟踪器；如有 NVIDIA GPU 则使用 GPU |
| `dev` | pytest, hypothesis, ruff, pyright | 测试和代码检查 |

### 界面库（`ui/package.json`，由 `npm install` 安装）
React 18、Mantine 7（组件）、zustand（状态）、Konva + react-konva（起始/结束画框编辑器）、
twgl.js（WebGL2 预览）、lucide-react（图标）、immer；使用 Vite 和 TypeScript 构建，用 Vitest 测试。

<a id="models"></a>
### 模型
首次使用时下载到 `%LOCALAPPDATA%\BeatFrame\models`（列于 `models/manifest.json`）：
| 模型 | 用途 | 大小 | 许可证 | 需要 |
|---|---|---|---|---|
| YuNet（`opencv_yunet`） | 人脸检测 | 0.2 MB | MIT | 核心安装 |
| BiRefNet-lite ONNX（`birefnet_lite`） | 主体 / 显著性分割 | 224 MB | MIT | `ai-cuda` 或 `ai-onnx`；用于 `full_gpu` |
| Beat This! `final0` | 节拍 / 强拍跟踪 | 77 MB | MIT | `ai-torch`（存放在 torch hub 缓存中） |
| Beat This! `small0` | 较小的节拍跟踪器 | 8.5 MB | MIT | `ai-torch` |

没有这些模型时，BeatFrame 会退回到内置算法（librosa 节拍跟踪、OpenCV Haar 人脸检测、谱残差显著性），
因此始终可以离线使用。

---

<a id="architecture"></a>
## 架构

每个 AI 模型和规划算法都位于 `beatframe.core.registry.StageRegistry` 中的一个类型化槽位之后。
各槽位之间只通过 Pydantic v2 Schema（`MusicMap`、`ImageAnalysis`、`FitReport`、`ProjectDocument`）
交换数据。每个槽位都有一条按硬件和许可证配置（`permissive` / `personal`）过滤的有序后备链。

- **配置**：`configs/profiles/full_gpu.yaml`、`lite_cpu.yaml`、`fast_dev.yaml`，以及虚拟的
  `auto` 配置。
- **阶段缓存**：SQLite + JSON，以资源哈希、阶段、提供程序、版本和配置为键。更换算法只会重新运行该阶段。
- **共享 GLSL 着色器**：`shared/shaders/` 同时驱动 WebGL2 预览和 moderngl 导出，保证预览与 MP4 一致。

| 分组 | 槽位 | 提供程序（`full_gpu` 中的默认项在前） |
|---|---|---|
| `music` | `decoder` | `ffmpeg_canonical_wav` |
| `music` | `beat_tracker` | `beat_this`, `librosa_plp` |
| `music` | `section_segmenter` | `repetition_chorus`, `librosa_laplacian`, `fixed_phrase_grid` |
| `music` | `intensity_model` | `two_level_lra`, `rms_normalized` |
| `music` | `clarity_gate` | `peak_ibi_stability`, `always_beat` |
| `vision` | `face_detector` | `opencv_yunet`, `opencv_haar_fallback` |
| `vision` | `saliency_detector` | `birefnet_lite`, `opencv_spectral_residual` |
| `vision` | `object_detector` | `null`（占位） |
| `vision` | `vlm_grounder` | `null`, `http_vlm` |
| `vision` | `quality_scorer` | `cv_quality_v1` |
| `planner` | `fit_advisor` | `integral_dstar`, `fixed_bpm_heuristic` |
| `planner` | `cut_planner` | `dp_beat_hierarchy`, `greedy_beat_snap`, `flow_mode_planner` |
| `planner` | `framing_planner` | `archetype_rule_v1`, `static_center` |
| `planner` | `transition_planner` | `loudness_adaptive`, `style_intensity_matrix`, `cuts_only` |
| `output` | `renderer` | `moderngl_glsl` |
| `output` | `encoder` | `ffmpeg_nvenc`, `ffmpeg_amf`, `ffmpeg_qsv`, `ffmpeg_x264` |
| `output` | `nle_exporter` | `fcpxml_a1_pan_rect`, `fcpxml_a2_transform`, `resolve_baked` |

仓库结构：`engine/`（Python 包 `beatframe`、API 服务器、命令行、桌面外壳）、`ui/`（React 工作室）、
`configs/profiles/`、`shared/shaders/`、`models/manifest.json`。

---

<a id="development"></a>
## 开发
```powershell
cd engine
uv run pytest                    # 引擎测试（单元测试 + 基于属性的测试）
uv run ruff check . ; uv run ruff format .
uv run pyright

cd ..\ui
npm test                         # 界面测试（Vitest）
npm run dev                      # Vite 开发服务器，端口 5173（将 /api 代理到 127.0.0.1:8000）
```
界面的修改只有在运行 `npm run build` 之后才会出现在桌面应用中。

---

<a id="license"></a>
## 许可证

MIT，参见 [LICENSE](LICENSE)。可选的 AI 模型在运行时从其发布者处下载，并保留各自的（MIT）许可证。
ffmpeg（包括其 GPL 许可的 x264 编码器）由用户自行安装，作为独立程序运行，不随本项目分发。
