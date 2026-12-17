# BeatFrame — Modular AI Photo-to-Music Studio (POC / MVP)

BeatFrame turns a folder of photos and a song into a beat-synced video with automatic face-safe Ken Burns framing, non-even music-driven pacing (denser cuts on choruses, calmer holds on verses), GPU MP4 rendering, and editable DaVinci Resolve FCPXML timelines.

## Modular Architecture

Every AI model and planning algorithm sits behind a typed `Protocol` slot in `beatframe.core.registry.StageRegistry` and communicates strictly through canonical Pydantic v2 schemas (`MusicMap`, `ImageAnalysis`, `FitReport`, `ProjectDocument`).

- **Profiles:** `configs/profiles/full_gpu.yaml`, `lite_cpu.yaml`, `fast_dev.yaml`
- **Fallback chains & Licence Gate:** Each slot supports ordered fallback chains filtered by GPU availability and licence profile (`permissive` vs `personal`).
- **Stage Cache:** SQLite + JSON content-addressed cache keyed by `(asset_sha256, stage, provider_id, version, config_hash)` — swapping an algorithm invalidates only that stage.
- **Shared GLSL Shaders:** `shared/shaders/quad.vert.glsl` and `composite.frag.glsl` power both the WebGL2 Studio preview and headless `moderngl` GPU export.

### Swappable Slots
| Group | Slot | Built-in Providers |
|---|---|---|
| `music` | `decoder` | `ffmpeg_canonical_wav` |
| `music` | `beat_tracker` | `beat_this` (MIT, optional torch), `librosa_plp` (ISC) |
| `music` | `section_segmenter` | `librosa_laplacian`, `fixed_phrase_grid` |
| `music` | `intensity_model` | `two_level_lra` (loudness-invariant), `rms_normalized` |
| `music` | `clarity_gate` | `peak_ibi_stability`, `always_beat` |
| `vision` | `face_detector` | `opencv_yunet` (MIT ONNX), `opencv_haar_fallback` |
| `vision` | `saliency_detector` | `birefnet_lite` (ONNX), `opencv_spectral_residual` |
| `vision` | `object_detector` | `null` (P1 seam for RF-DETR) |
| `vision` | `vlm_grounder` | `null`, `http_vlm` (OpenAI-compatible: Ollama/vLLM/Qwen3-VL/Gemini/OpenAI) |
| `vision` | `quality_scorer` | `cv_quality_v1` |
| `planner` | `fit_advisor` | `integral_dstar`, `fixed_bpm_heuristic` |
| `planner` | `cut_planner` | `dp_beat_hierarchy` (Numba DP), `greedy_beat_snap`, `flow_mode_planner` |
| `planner` | `framing_planner` | `archetype_rule_v1`, `static_center` |
| `planner` | `transition_planner` | `style_intensity_matrix`, `cuts_only` |
| `output` | `renderer` | `moderngl_glsl` (2× supersampled) |
| `output` | `encoder` | `ffmpeg_nvenc`, `ffmpeg_x264` |
| `output` | `nle_exporter` | `fcpxml_a1_pan_rect`, `fcpxml_a2_transform`, `resolve_baked` |

## Quick Start

Requirements (Windows 10/11, no specific GPU needed):
- [uv](https://docs.astral.sh/uv/) (installs Python 3.12 for you) and Node.js 18+
- ffmpeg on `PATH`, e.g. `winget install Gyan.FFmpeg` (then open a new terminal)
- Any graphics driver with OpenGL 3.3 (Intel / AMD / NVIDIA) for MP4 rendering. An NVIDIA GPU is
  only used when present (NVENC encoding, optional CUDA AI models); otherwise the CPU paths are used.
- The desktop window uses Microsoft Edge WebView2, which ships with Windows 11.

### 0. First-time setup (from the repository root)
```powershell
cd engine
uv sync --extra dev        # Python engine + dev tools
cd ..\ui
npm install
npm run build              # the desktop app serves the built UI from ui/dist
```

### 1. Desktop Studio App (pywebview + React/WebGL2 + FastAPI)
```powershell
cd engine
uv run app.py
```
Click **Try the demo project** to explore immediately, or select your own photos folder and MP3/WAV track. Open **Algorithms & AI** in the top bar to swap providers live.

### 2. Headless CLI
```powershell
cd engine

# Inspect all registered modular plugins & availability
uv run beatframe plugins

# Generate a beat-synced project + MP4 + DaVinci Resolve package
uv run beatframe make D:\Photos\Trip D:\Music\song.mp3 --mp4 out.mp4 --resolve out_resolve

# Override any algorithm or AI model from the command line
uv run beatframe make D:\Photos\Trip D:\Music\song.mp3 `
  --override planner.cut_planner.provider=greedy_beat_snap `
  --override output.nle_exporter.provider=fcpxml_a2_transform

# A/B benchmark two cut-planning algorithms on the same song
uv run beatframe bench D:\Photos\Trip D:\Music\song.mp3
```

### 3. Optional Full PyTorch / Beat This! GPU Extra
```powershell
cd engine
uv sync --extra dev --extra ai-onnx --extra ai-torch
```

## License

MIT, see [LICENSE](LICENSE). Optional AI models downloaded at runtime (listed in `models/manifest.json`) carry their own licences.
