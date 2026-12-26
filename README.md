# BeatFrame: AI photo-to-music video studio (POC / MVP)

**English** | [简体中文](README.zh-CN.md) | [日本語](README.ja.md) | [Español](README.es.md) | [Français](README.fr.md)

BeatFrame turns a set of photos and a song into a beat-synced slideshow video. It detects the
beats, sections and energy of the song, finds faces and subjects in every photo, and plans the
cuts, Ken Burns pan/zoom moves and transitions to match the music. You can then fine-tune
everything in a desktop studio and export an MP4 or an editable DaVinci Resolve timeline.

Everything runs locally on your PC (Windows 10/11). No account or cloud service is needed.

- [Features](#features)
- [Technical features](#technical-features)
- [Requirements and installation](#requirements-and-installation)
- [Using the desktop studio](#using-the-desktop-studio)
- [Command-line usage (sample commands)](#command-line-usage-sample-commands)
- [Dependencies](#dependencies)
- [Architecture](#architecture)
- [Development](#development)
- [License](#license)

---

## Features

### Music analysis
- **Beat and downbeat tracking**: Beat This! neural tracker (GPU or CPU), with a librosa fallback.
- **Song structure**: intro / verse / chorus / bridge / outro sections, found by repetition (works
  on loud, heavily mastered songs too). Choruses are paced faster.
- **Energy curve**: loudness-invariant intensity (calm / medium / high) drives cut density.
- **Beat or flow mode**: songs without a clear beat (ambient, classical) switch to phrase-based
  "flow" cutting automatically.
- **Auto-trim**: silence at the start and end of the song is skipped; choose any part of the song
  to use (minimum 5 s) with a fade-out.
- **Formats**: MP3, WAV, FLAC, M4A and anything else ffmpeg can decode.

### Photo analysis
- **Face detection**: YuNet (ONNX), with an OpenCV Haar fallback.
- **Subject / saliency detection**: BiRefNet-lite segmentation (GPU), with a fast OpenCV
  spectral-residual fallback.
- **Quality scoring**: sharpness and exposure, used to rank photos.
- **Optional VLM grounding**: send photos to any OpenAI-compatible vision model (Ollama, vLLM,
  Qwen-VL, OpenAI, Gemini) for captions and subject boxes.
- **Formats**: JPG, PNG, HEIC/HEIF, TIFF, WebP, BMP. EXIF orientation is respected, and photos can
  be sorted by capture date.

### Automatic planning
- **Fit advisor**: checks whether the number of photos fits the song length and offers one-click
  fixes (trim the song, relax / speed up the pace, drop the weakest photos, keep all).
- **Cut planner**: dynamic programming over the beat hierarchy (downbeats, beats, accents). Cuts
  land on strong beats, faster in loud sections, slower in calm ones.
- **Face-safe Ken Burns framing**: start/end pan-zoom rectangles that keep faces and subjects in
  frame, calibrated against hand-made muvee Reveal edits.
- **Transitions chosen from the music**: dissolves or dips to white based on loudness, and flashes
  on chorus entrances.
- **Styles**: pace (auto / relaxed / balanced / energetic), movement (subtle / normal / dramatic),
  transitions (smooth / mixed / punchy / cuts only), and a seed for alternative variations.

### Desktop studio (editing)
- **Live WebGL2 preview**, rendered with the same shaders as the final MP4.
- **Zoomable music timeline**: section bands, energy ribbon, waveform with beat grid, time ruler.
  Zoom with +/- or the mouse wheel and scroll with Shift+wheel or the overview scrollbar.
- **Roll-edit cuts**: drag a cut between two photos; it snaps to beats (hold Alt for free movement).
- **Start/End motion editor**: drag and resize the start and end frames on each photo, swap them,
  cycle AI suggestions, pick the easing (linear / ease in / ease out / ease in-out), or set the
  photo to Auto, Manual or No motion. Includes a filmstrip and ←/→ navigation.
- **Transitions per photo**: 11 types (cut, dissolve, dip to black, dip to white, flash, wipe
  left/right, push left/right, zoom through, iris), with adjustable duration, "Auto" (from the
  music) and "apply to all".
- **Photo bin**: add, remove and drag to reorder photos, or arrange them by date, file name or
  shuffle. The video is re-cut automatically and your edits stay with their photo.
- **Drag and drop**: drop photos or folders from Explorer between two photos to insert them there.
  Only the new photos are analysed.
- **Change song**: pick another song, or drop one on the window. The video is re-cut to it without
  re-analysing the photos, and your locked edits are kept.
- **Song range**: choose which part of the song to use.
- **Output formats**: 16:9 (1920×1080), 9:16 vertical (1080×1920), 1:1 (1080×1080),
  4:5 (1080×1350), or a custom size from the command line.
- **Algorithms & AI drawer**: swap any algorithm or AI model live (see [Architecture](#architecture)).
- **Undo / redo** for every edit.
- **Save / Open projects** (Ctrl+S, Ctrl+Shift+S, Ctrl+O): one `MyTrip.beatframe` file (a zip)
  holds the timeline and all edits, the song and photo analysis, and the undo history, so nothing
  is re-analysed when you reopen it. Photos and the song are linked, not copied; moved files are
  found again if they sit next to the project file.

### Export
- **MP4 (H.264 + AAC)**: rendered on the GPU via OpenGL with 2× supersampling, encoded with NVIDIA
  NVENC, AMD AMF or Intel Quick Sync when available, otherwise CPU x264. Runs in the background
  with progress, and you can keep editing.
- **DaVinci Resolve**: editable FCPXML timelines (Path A1: Dynamic Zoom pan rectangles, or Path
  A2: keyframed Transform), or exact baked ProRes 422 HQ clips plus a timeline. Transitions Resolve
  cannot reproduce are baked into the MP4 only.
- **Sync audit**: checks a rendered MP4's visual cuts against the planned beats.

---

## Technical features

### GPU / CPU auto-detection
At startup (in the background) the engine checks the hardware once and caches the result:
- **Graphics cards** from Windows (NVIDIA / AMD / Intel). Software adapters such as "Microsoft
  Basic Display" or Remote Desktop don't count as GPUs.
- **CUDA**: whether PyTorch can use an NVIDIA GPU.
- **ONNX Runtime**: which execution providers it has (CUDA, CPU).
- **Hardware video encoders**: NVENC, AMF and Quick Sync are each tested by encoding one real frame
  with the exact settings used for export. Being compiled into ffmpeg isn't enough, because most
  Windows ffmpeg builds include all three whatever GPU you have.

The result is shown as a badge on the start screen and in the Algorithms & AI drawer (hover for
details), and reported by `GET /api/health`. If an NVIDIA GPU is present but the GPU AI packages
aren't installed, the badge shows the exact install command.

### The `auto` engine profile (default)
| Detected | Profile | AI models | Rendering |
|---|---|---|---|
| NVIDIA GPU with CUDA packages | `full_gpu` | Beat This! + BiRefNet on the GPU | 2× supersampling |
| NVIDIA GPU without them, AMD, Intel, or no GPU | `lite_cpu` | CPU models (Beat This! on CPU if installed, OpenCV saliency) | 1× |

You can always pick `full_gpu`, `lite_cpu` or `fast_dev` by hand (UI or `--profile`).
DirectML (AMD/Intel GPU AI) was measured and gave no real speed-up for the BiRefNet model
(4.8 s vs 5.0 s per photo on the CPU), so non-NVIDIA GPUs run the AI models on the CPU. They still
get hardware video encoding.

### Failover, step by step
| Stage | First choice | Falls back to | When |
|---|---|---|---|
| Video encoder | NVIDIA NVENC | AMD AMF → Intel Quick Sync → CPU x264 | the test encode fails or the encoder is missing |
| Mid-export failure | the chosen GPU encoder | re-render and encode with CPU x264 | the GPU encode fails partway (e.g. driver reset) |
| Beat tracking | Beat This! `final0` (CUDA, else CPU) | Beat This! `small0` → librosa PLP | torch/beat-this not installed or a model unavailable |
| Subject detection | BiRefNet-lite (CUDA, else CPU ONNX) | OpenCV spectral residual | ONNX Runtime or weights missing (weights download in the background) |
| Face detection | YuNet (ONNX via OpenCV) | OpenCV Haar cascade | model can't be downloaded (offline) |
| ONNX execution | CUDA execution provider | CPU execution provider | CUDA libraries not loadable |
| Rhythm | beat-synced cutting | phrase-based "flow" cutting | the song has no clear beat |
| Opening a project | saved photo/song paths | same files relative to the project file | media was moved together with the project |

Every fallback is automatic. `uv run beatframe plugins` shows each provider as available or not,
with the reason (e.g. "h264_amf unusable on this machine").

### Reliability and data safety
- **Content-addressed stage cache** (`%LOCALAPPDATA%\BeatFrame\cache`, SQLite + JSON): results are
  keyed by file hash, stage, provider, provider version and settings. Re-plans reuse analysis, and
  swapping one algorithm only re-runs that stage.
- **Atomic project saves**: written to a temporary file and swapped in, so a crash during save never
  corrupts an existing project. Saving refuses to overwrite files that aren't BeatFrame projects.
- **Versioned project format** (`beatframe.bundle/1`): newer, unknown versions are rejected with a
  clear message, and projects saved as folders by earlier builds still open.
- **No re-plan on open**: a saved project comes back exactly as saved, including manual edits and
  undo history. Missing media is reported without blocking the open, and caches that were cleared
  (preview images, decoded audio) are rebuilt.
- **Verified model downloads**: SHA-256 checked, downloaded to a `.part` file first.
- **User edits are protected**: locked motion, transitions and cuts survive re-plans and follow
  their photo when photos are added, removed or reordered.
- **Unsaved-changes tracking**: compares the project with its last-saved state, so undoing back to
  the saved state clears the "unsaved" dot.

### Performance
- **GPU rendering**: OpenGL (moderngl) renders frames with 2× supersampling and streams them to
  ffmpeg without temporary files.
- **One shader set** (`shared/shaders/`) for both the WebGL2 preview and the export, so the preview
  matches the MP4 (parity-tested).
- **Background export jobs** with WebSocket progress; the studio stays usable during an export.
- **Fast timeline**: the waveform is drawn on a canvas from a precomputed peak pyramid, so zooming
  stays smooth on long songs.
- **Cut planning**: Numba-compiled dynamic programming.
- **CUDA library reuse**: onnxruntime-gpu uses the CUDA/cuDNN libraries that ship with PyTorch, so
  no separate CUDA Toolkit install is needed.

### Modularity and licensing
- **Plugin registry**: every algorithm/model is a provider in a slot with an ordered fallback
  chain; swap any of them live from the UI or with `--override`.
- **Licence gate**: the default `permissive` profile only allows providers with permissive licences
  (MIT, Apache, BSD, ISC, LGPL). `personal` allows everything. ffmpeg's x264 is allowed because it
  runs as a separate program you installed; it isn't part of BeatFrame and doesn't affect your
  videos' licence.
- **Schemas as contracts**: stages exchange only Pydantic v2 documents, and the UI types mirror them.

---

## Requirements and installation

### What you need
| Requirement | Notes |
|---|---|
| Windows 10 or 11 | Linux/macOS untested. |
| [uv](https://docs.astral.sh/uv/) | Python package manager. Installs Python 3.12 for you. `winget install astral-sh.uv` |
| [Node.js](https://nodejs.org/) 18+ | Builds the studio UI. `winget install OpenJS.NodeJS.LTS` |
| ffmpeg on `PATH` | Audio decoding and MP4 encoding. `winget install Gyan.FFmpeg`, then open a new terminal. |
| Graphics driver with OpenGL 3.3 | Any Intel / AMD / NVIDIA GPU. Used for rendering. |
| Microsoft Edge WebView2 | The desktop window. Included in Windows 11. |
| NVIDIA GPU (optional) | Runs the AI models on the GPU (CUDA). Any recent driver. |

### Install
From the repository root:
```powershell
# 1. Python engine
cd engine
uv sync --extra dev                                   # core engine + test/lint tools

# 2. Choose ONE AI option (recommended; the app also works without it):
uv sync --extra dev --extra ai-cuda --extra ai-torch  # NVIDIA GPU: AI models on the GPU (~3 GB)
uv sync --extra dev --extra ai-onnx --extra ai-torch  # no NVIDIA GPU: same AI models on the CPU

# 3. Studio UI
cd ..\ui
npm install
npm run build                                         # the desktop app serves ui/dist
```

The AI model weights are downloaded automatically on first use (see [Models](#models)). To fetch
them in advance:
```powershell
cd engine
uv run beatframe models --download all
```

Check what was detected and which algorithms are available:
```powershell
uv run beatframe plugins
```

---

## Using the desktop studio
```powershell
cd engine
uv run app.py
```
1. Add photos (files or a whole folder) and a song, pick the video format, then click **Make It**.
   Or click **Try the demo project**, or **Open project…** to continue a saved one.
2. Watch the preview, adjust the style (pace / movement / transitions / format), drag cuts on the
   timeline, and double-click a photo to edit its start/end motion.
3. **Save** (Ctrl+S) to a `.beatframe` file whenever you like.
4. **Export**: render an MP4, or export a DaVinci Resolve package.

For UI development, run `npm run dev` in `ui/` (Vite on port 5173) with the engine API on port 8000.
See [Development](#development).

---

## Command-line usage (sample commands)

All commands run from `engine/`:

```powershell
# Make a project + MP4 (auto-detected hardware and profile)
uv run beatframe make D:\Photos\Trip D:\Music\song.mp3 --mp4 trip.mp4

# Vertical video for Reels/TikTok, energetic pace, punchy transitions
uv run beatframe make D:\Photos\Trip D:\Music\song.mp3 --aspect 9:16 `
  --pace energetic --transitions punchy --mp4 trip_vertical.mp4

# Square video at 30 fps, subtle movement, a different variation (seed)
uv run beatframe make D:\Photos\Trip D:\Music\song.mp3 --aspect 1:1 --fps 30 `
  --movement subtle --seed 7 --mp4 trip_square.mp4

# Custom resolution
uv run beatframe make D:\Photos\Trip D:\Music\song.mp3 --width 2560 --height 1440 --mp4 trip_1440p.mp4

# Also export a DaVinci Resolve package, and save the project JSON elsewhere
uv run beatframe make D:\Photos\Trip D:\Music\song.mp3 --resolve trip_resolve --project trip.json

# Choose an engine profile: auto (default) | full_gpu | lite_cpu | fast_dev
uv run beatframe make D:\Photos\Trip D:\Music\song.mp3 --profile lite_cpu --mp4 trip.mp4

# Swap any algorithm or model with --override slot.path=value
uv run beatframe make D:\Photos\Trip D:\Music\song.mp3 `
  --override planner.cut_planner.provider=greedy_beat_snap `
  --override output.nle_exporter.provider=fcpxml_a2_transform --resolve trip_resolve_a2

# Force CPU encoding, or a slower/higher-quality x264
uv run beatframe make D:\Photos\Trip D:\Music\song.mp3 `
  --override output.encoder.provider=ffmpeg_x264 --override output.encoder.crf=16 --mp4 trip_hq.mp4

# Use a local vision-language model (Ollama) for photo captions/subjects
#   (set BEATFRAME_VLM_API_KEY only if the server needs a key)
uv run beatframe make D:\Photos\Trip D:\Music\song.mp3 `
  --override vision.vlm_grounder.provider=http_vlm `
  --override vision.vlm_grounder.base_url=http://127.0.0.1:11434/v1 `
  --override vision.vlm_grounder.model=qwen3-vl:4b --mp4 trip.mp4

# A/B compare two configurations on the same inputs (cut count, pacing, timing)
uv run beatframe bench D:\Photos\Trip D:\Music\song.mp3 --a full_gpu --b lite_cpu
uv run beatframe bench D:\Photos\Trip D:\Music\song.mp3 `
  --override-b planner.cut_planner.provider=greedy_beat_snap

# Check that a rendered MP4's cuts land on the planned beats
uv run beatframe audit trip.mp4 project.json

# Inspect algorithms, profiles and models
uv run beatframe plugins
uv run beatframe profiles
uv run beatframe models
uv run beatframe models --download birefnet_lite

# Export the project JSON Schema (used for the UI's TypeScript types)
uv run beatframe schema-export --out project.schema.json
```

`make` options: `--project/-o` (project JSON, default `project.json`), `--mp4`, `--resolve`,
`--profile/-p`, `--override` (repeatable), `--pace`, `--movement`, `--transitions`, `--fps`
(default 60), `--aspect/-a` (16:9, 9:16, 1:1, 4:5), `--width` + `--height`, `--seed`.

---

## Dependencies

### System tools
ffmpeg, a GPU driver with OpenGL 3.3, and WebView2 (see [Requirements](#what-you-need)).

### Python libraries (`engine/pyproject.toml`, installed by `uv sync`)
| Area | Libraries |
|---|---|
| Core / schemas | pydantic, pyyaml, numpy, scipy |
| Audio and music | librosa, soundfile, pyloudnorm, numba |
| Images and vision | opencv-python, pillow, pillow-heif, scikit-image, scenedetect |
| Rendering | moderngl (OpenGL) |
| Export | lxml (FCPXML) |
| App / API / CLI | fastapi, uvicorn, httpx, pywebview, typer, rich |

Optional extras (pick one of `ai-cuda` / `ai-onnx`):
| Extra | Installs | Purpose |
|---|---|---|
| `ai-cuda` | onnxruntime-gpu (CUDA 12 builds) | Runs BiRefNet on an NVIDIA GPU |
| `ai-onnx` | onnxruntime (CPU) | Runs BiRefNet on the CPU |
| `ai-torch` | torch + torchaudio (CUDA 12.6 build on Windows), beat-this, einops, rotary-embedding-torch, soxr | Beat This! beat tracker; uses the NVIDIA GPU if present |
| `dev` | pytest, hypothesis, ruff, pyright | Tests and code checks |

### UI libraries (`ui/package.json`, installed by `npm install`)
React 18, Mantine 7 (components), zustand (state), Konva + react-konva (start/end frame editor),
twgl.js (WebGL2 preview), lucide-react (icons), immer; built with Vite and TypeScript, tested with
Vitest.

### Models
Downloaded on first use into `%LOCALAPPDATA%\BeatFrame\models` (listed in `models/manifest.json`):
| Model | Used for | Size | Licence | Needs |
|---|---|---|---|---|
| YuNet (`opencv_yunet`) | Face detection | 0.2 MB | MIT | core install |
| BiRefNet-lite ONNX (`birefnet_lite`) | Subject / saliency segmentation | 224 MB | MIT | `ai-cuda` or `ai-onnx`; used by `full_gpu` |
| Beat This! `final0` | Beat / downbeat tracking | 77 MB | MIT | `ai-torch` (stored in the torch hub cache) |
| Beat This! `small0` | Smaller beat tracker | 8.5 MB | MIT | `ai-torch` |

Without these models, BeatFrame falls back to the built-in algorithms (librosa beat tracking,
OpenCV Haar faces, spectral-residual saliency), so it always works offline.

---

## Architecture

Every AI model and planning algorithm sits behind a typed slot in
`beatframe.core.registry.StageRegistry`. Slots exchange data only through Pydantic v2 schemas
(`MusicMap`, `ImageAnalysis`, `FitReport`, `ProjectDocument`). Each slot has an ordered fallback
chain filtered by hardware and licence profile (`permissive` / `personal`).

- **Profiles**: `configs/profiles/full_gpu.yaml`, `lite_cpu.yaml`, `fast_dev.yaml`, plus the
  virtual `auto` profile.
- **Stage cache**: SQLite + JSON, keyed by asset hash, stage, provider, version and config. Swapping
  an algorithm only re-runs that stage.
- **Shared GLSL shaders**: `shared/shaders/` drive both the WebGL2 preview and the moderngl export,
  so the preview matches the MP4.

| Group | Slot | Providers (default first in `full_gpu`) |
|---|---|---|
| `music` | `decoder` | `ffmpeg_canonical_wav` |
| `music` | `beat_tracker` | `beat_this`, `librosa_plp` |
| `music` | `section_segmenter` | `repetition_chorus`, `librosa_laplacian`, `fixed_phrase_grid` |
| `music` | `intensity_model` | `two_level_lra`, `rms_normalized` |
| `music` | `clarity_gate` | `peak_ibi_stability`, `always_beat` |
| `vision` | `face_detector` | `opencv_yunet`, `opencv_haar_fallback` |
| `vision` | `saliency_detector` | `birefnet_lite`, `opencv_spectral_residual` |
| `vision` | `object_detector` | `null` (placeholder) |
| `vision` | `vlm_grounder` | `null`, `http_vlm` |
| `vision` | `quality_scorer` | `cv_quality_v1` |
| `planner` | `fit_advisor` | `integral_dstar`, `fixed_bpm_heuristic` |
| `planner` | `cut_planner` | `dp_beat_hierarchy`, `greedy_beat_snap`, `flow_mode_planner` |
| `planner` | `framing_planner` | `archetype_rule_v1`, `static_center` |
| `planner` | `transition_planner` | `loudness_adaptive`, `style_intensity_matrix`, `cuts_only` |
| `output` | `renderer` | `moderngl_glsl` |
| `output` | `encoder` | `ffmpeg_nvenc`, `ffmpeg_amf`, `ffmpeg_qsv`, `ffmpeg_x264` |
| `output` | `nle_exporter` | `fcpxml_a1_pan_rect`, `fcpxml_a2_transform`, `resolve_baked` |

Repository layout: `engine/` (Python package `beatframe`, API server, CLI, desktop shell),
`ui/` (React studio), `configs/profiles/`, `shared/shaders/`, `models/manifest.json`.

---

## Development
```powershell
cd engine
uv run pytest                    # engine tests (unit + property-based)
uv run ruff check . ; uv run ruff format .
uv run pyright

cd ..\ui
npm test                         # UI tests (Vitest)
npm run dev                      # Vite dev server on :5173 (proxies /api to 127.0.0.1:8000)
```
UI changes only show up in the desktop app after `npm run build`.

---

## License

MIT, see [LICENSE](LICENSE). The optional AI models are downloaded at runtime from their
publishers and keep their own (MIT) licences. ffmpeg (including its GPL x264 encoder) is
installed separately by the user, runs as a separate program and is not distributed with this
project.
