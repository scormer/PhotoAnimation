# BeatFrame: estudio de vídeo con IA a partir de fotos y música (POC / MVP)

[English](README.md) | [简体中文](README.zh-CN.md) | [日本語](README.ja.md) | **Español** | [Français](README.fr.md)

> Esta es una traducción del [README.md](README.md) en inglés y puede ir con retraso. En caso de diferencias, prevalece la versión en inglés.

BeatFrame convierte un conjunto de fotos y una canción en un vídeo de diapositivas sincronizado con
el ritmo. Detecta los golpes, las secciones y la energía de la canción, encuentra las caras y los
sujetos de cada foto, y planifica los cortes, los movimientos Ken Burns de paneo/zoom y las
transiciones para que encajen con la música. Después puedes ajustarlo todo en un estudio de
escritorio y exportar un MP4 o una línea de tiempo editable de DaVinci Resolve.

Todo se ejecuta localmente en tu PC (Windows 10/11). No necesitas cuenta ni servicios en la nube.

- [Funciones](#features)
- [Características técnicas](#technical-features)
- [Requisitos e instalación](#requirements-and-installation)
- [Uso del estudio de escritorio](#using-the-desktop-studio)
- [Uso por línea de comandos (comandos de ejemplo)](#command-line-usage-sample-commands)
- [Dependencias](#dependencies)
- [Arquitectura](#architecture)
- [Desarrollo](#development)
- [Licencia](#license)

---

<a id="features"></a>
## Funciones

### Análisis musical
- **Detección de pulsos y tiempos fuertes**: rastreador neuronal Beat This! (GPU o CPU), con
  librosa como alternativa.
- **Estructura de la canción**: intro / estrofa / estribillo / puente / outro, detectados por
  repetición (también funciona con canciones muy masterizadas y con mucho volumen). Los
  estribillos se montan con un ritmo más rápido.
- **Curva de energía**: una intensidad independiente del volumen (tranquila / media / alta)
  determina la densidad de cortes.
- **Modo ritmo o modo flujo**: las canciones sin un pulso claro (ambient, clásica) pasan
  automáticamente a un corte por frases, en modo "flujo".
- **Recorte automático**: se omite el silencio al principio y al final de la canción; puedes elegir
  cualquier fragmento de la canción (mínimo 5 s) con fundido de salida.
- **Formatos**: MP3, WAV, FLAC, M4A y cualquier otro que ffmpeg pueda decodificar.

### Análisis de fotos
- **Detección de caras**: YuNet (ONNX), con OpenCV Haar como alternativa.
- **Detección de sujeto / prominencia**: segmentación BiRefNet-lite (GPU), con una alternativa
  rápida de residuo espectral de OpenCV.
- **Puntuación de calidad**: nitidez y exposición, para ordenar las fotos.
- **Localización opcional con VLM**: envía las fotos a cualquier modelo de visión compatible con
  OpenAI (Ollama, vLLM, Qwen-VL, OpenAI, Gemini) para obtener descripciones y recuadros de sujetos.
- **Formatos**: JPG, PNG, HEIC/HEIF, TIFF, WebP, BMP. Se respeta la orientación EXIF y las fotos se
  pueden ordenar por fecha de captura.

### Planificación automática
- **Asesor de ajuste**: comprueba si el número de fotos encaja con la duración de la canción y
  ofrece arreglos con un clic (recortar la canción, ritmo más pausado / más rápido, quitar las fotos
  más flojas, conservarlas todas).
- **Planificador de cortes**: programación dinámica sobre la jerarquía rítmica (tiempos fuertes,
  pulsos, acentos). Los cortes caen en los pulsos fuertes: más rápidos en las partes intensas, más
  lentos en las tranquilas.
- **Encuadre Ken Burns que protege las caras**: rectángulos de inicio/fin de paneo y zoom que
  mantienen caras y sujetos dentro del encuadre, calibrados con ediciones hechas a mano en
  muvee Reveal.
- **Transiciones elegidas según la música**: fundidos encadenados o a blanco según el volumen, y
  destellos al entrar el estribillo.
- **Estilos**: ritmo (auto / pausado / equilibrado / enérgico), movimiento (sutil / normal /
  dramático), transiciones (suaves / mixtas / contundentes / solo cortes) y una semilla para generar
  variaciones.

### Estudio de escritorio (edición)
- **Vista previa WebGL2 en tiempo real**, renderizada con los mismos shaders que el MP4 final.
- **Línea de tiempo musical con zoom**: bandas de secciones, cinta de energía, forma de onda con
  cuadrícula de pulsos y regla de tiempo. Zoom con +/- o la rueda del ratón; desplazamiento con
  Mayús+rueda o la barra de vista general.
- **Edición por rodillo (roll)**: arrastra un corte entre dos fotos; se ajusta a los pulsos (mantén
  Alt para moverlo libremente).
- **Editor de movimiento de inicio/fin**: arrastra y redimensiona los encuadres de inicio y fin de
  cada foto, intercámbialos, recorre las sugerencias de la IA, elige la curva de aceleración
  (lineal / entrada suave / salida suave / entrada y salida suaves) o pon la foto en Auto
  (automático), Manual o No motion (sin movimiento). Incluye una tira de película y navegación con ←/→.
- **Transiciones por foto**: 11 tipos (corte, fundido encadenado, fundido a negro, fundido a blanco,
  destello, cortinilla izquierda/derecha, empuje izquierda/derecha, zoom a través, iris), con
  duración ajustable, "Auto" (según la música) y "aplicar a todas".
- **Bandeja de fotos**: añade, elimina y arrastra para reordenar fotos, u ordénalas por fecha,
  nombre de archivo o al azar. El vídeo se vuelve a cortar automáticamente y tus ediciones siguen a
  su foto.
- **Arrastrar y soltar**: suelta fotos o carpetas desde el Explorador entre dos fotos para
  insertarlas ahí. Solo se analizan las fotos nuevas.
- **Cambiar canción**: elige otra canción o suéltala en la ventana. El vídeo se vuelve a cortar sin
  analizar de nuevo las fotos y se conservan tus ediciones bloqueadas.
- **Rango de la canción**: elige qué parte de la canción usar.
- **Formatos de salida**: 16:9 (1920×1080), 9:16 vertical (1080×1920), 1:1 (1080×1080),
  4:5 (1080×1350), o un tamaño personalizado desde la línea de comandos.
- **Panel Algorithms & AI**: cambia en directo cualquier algoritmo o modelo de IA (consulta
  [Arquitectura](#architecture)).
- **Deshacer / rehacer** para cada edición.
- **Guardar / abrir proyectos** (Ctrl+S, Ctrl+Mayús+S, Ctrl+O): un único archivo
  `MyTrip.beatframe` (un zip) contiene la línea de tiempo con todas las ediciones, el análisis de la
  canción y de las fotos, y el historial de deshacer, así que no se vuelve a analizar nada al
  reabrirlo. Las fotos y la canción se enlazan, no se copian; los archivos movidos se vuelven a
  encontrar si están junto al archivo del proyecto.

### Exportación
- **MP4 (H.264 + AAC)**: renderizado en la GPU mediante OpenGL con supermuestreo 2×, codificado con
  NVIDIA NVENC, AMD AMF o Intel Quick Sync si están disponibles; si no, con x264 en la CPU. Se
  ejecuta en segundo plano con indicador de progreso y puedes seguir editando.
- **DaVinci Resolve**: líneas de tiempo FCPXML editables (ruta A1: rectángulos de paneo de Dynamic
  Zoom, o ruta A2: Transform con fotogramas clave), o clips ProRes 422 HQ renderizados exactamente
  más una línea de tiempo. Las transiciones que Resolve no puede reproducir solo se incluyen en el MP4.
- **Auditoría de sincronía**: comprueba que los cortes visuales de un MP4 renderizado coinciden con
  los pulsos planificados.

---

<a id="technical-features"></a>
## Características técnicas

### Detección automática de GPU / CPU
Al arrancar (en segundo plano), el motor revisa el hardware una vez y guarda el resultado:
- **Tarjetas gráficas** según Windows (NVIDIA / AMD / Intel). Los adaptadores por software como
  "Microsoft Basic Display" o el Escritorio remoto no cuentan como GPU.
- **CUDA**: si PyTorch puede usar una GPU NVIDIA.
- **ONNX Runtime**: qué proveedores de ejecución tiene (CUDA, CPU).
- **Codificadores de vídeo por hardware**: NVENC, AMF y Quick Sync se prueban codificando un
  fotograma real con exactamente los mismos ajustes que la exportación. No basta con que estén
  compilados en ffmpeg, porque la mayoría de las versiones de ffmpeg para Windows incluyen los tres,
  tengas la GPU que tengas.

El resultado se muestra como una insignia en la pantalla de inicio y en el panel Algorithms & AI
(pasa el ratón por encima para ver los detalles), y lo devuelve `GET /api/health`. Si hay una GPU
NVIDIA pero no están instalados los paquetes de IA para GPU, la insignia muestra el comando exacto
de instalación.

### Perfil de motor `auto` (predeterminado)
| Detectado | Perfil | Modelos de IA | Renderizado |
|---|---|---|---|
| GPU NVIDIA con los paquetes CUDA | `full_gpu` | Beat This! + BiRefNet en la GPU | Supermuestreo 2× |
| GPU NVIDIA sin esos paquetes, AMD, Intel o sin GPU | `lite_cpu` | Modelos de CPU (Beat This! en la CPU si está instalado, prominencia con OpenCV) | 1× |

Siempre puedes elegir `full_gpu`, `lite_cpu` o `fast_dev` a mano (en la interfaz o con
`--profile`). Se midió DirectML (IA en GPU AMD/Intel) y no aportó una aceleración real para el
modelo BiRefNet (4,8 s frente a 5,0 s por foto en la CPU), así que en las GPU que no son NVIDIA los
modelos de IA se ejecutan en la CPU. Aun así, siguen usando la codificación de vídeo por hardware.

### Conmutación por error, paso a paso
| Etapa | Primera opción | Alternativa | Cuándo |
|---|---|---|---|
| Codificador de vídeo | NVIDIA NVENC | AMD AMF → Intel Quick Sync → x264 en CPU | falla la codificación de prueba o falta el codificador |
| Fallo a mitad de exportación | el codificador GPU elegido | se vuelve a renderizar y se codifica con x264 en CPU | la codificación por GPU falla a mitad (p. ej., reinicio del controlador) |
| Detección de pulsos | Beat This! `final0` (CUDA; si no, CPU) | Beat This! `small0` → librosa PLP | torch/beat-this no instalados o modelo no disponible |
| Detección de sujeto | BiRefNet-lite (CUDA; si no, ONNX en CPU) | residuo espectral de OpenCV | falta ONNX Runtime o los pesos (los pesos se descargan en segundo plano) |
| Detección de caras | YuNet (ONNX mediante OpenCV) | cascada Haar de OpenCV | no se puede descargar el modelo (sin conexión) |
| Ejecución ONNX | proveedor de ejecución CUDA | proveedor de ejecución CPU | no se pueden cargar las bibliotecas CUDA |
| Ritmo | corte sincronizado con el pulso | corte por frases en modo "flujo" | la canción no tiene un pulso claro |
| Abrir un proyecto | rutas guardadas de fotos/canción | los mismos archivos relativos al archivo del proyecto | los medios se movieron junto con el proyecto |

Todas las alternativas son automáticas. `uv run beatframe plugins` muestra si cada proveedor está
disponible o no, y el motivo (p. ej., "h264_amf unusable on this machine").

### Fiabilidad y seguridad de los datos
- **Caché de etapas direccionada por contenido** (`%LOCALAPPDATA%\BeatFrame\cache`, SQLite + JSON):
  los resultados se indexan por hash del archivo, etapa, proveedor, versión del proveedor y ajustes.
  Al volver a planificar se reutiliza el análisis, y cambiar un algoritmo solo vuelve a ejecutar esa
  etapa.
- **Guardado atómico de proyectos**: se escribe en un archivo temporal que luego reemplaza al
  original, así que un fallo durante el guardado nunca corrompe un proyecto existente. Se niega a
  sobrescribir archivos que no sean proyectos de BeatFrame.
- **Formato de proyecto versionado** (`beatframe.bundle/1`): las versiones nuevas desconocidas se
  rechazan con un mensaje claro, y los proyectos guardados como carpetas por versiones anteriores
  siguen abriéndose.
- **Sin replanificación al abrir**: un proyecto guardado vuelve exactamente como se guardó, incluidas
  las ediciones manuales y el historial de deshacer. Los medios que faltan se notifican sin impedir la
  apertura, y las cachés borradas (imágenes de vista previa, audio decodificado) se reconstruyen.
- **Descargas de modelos verificadas**: se comprueba el SHA-256 y se descarga primero a un archivo `.part`.
- **Tus ediciones están protegidas**: el movimiento, las transiciones y los cortes bloqueados
  sobreviven a las replanificaciones y siguen a su foto al añadir, quitar o reordenar fotos.
- **Seguimiento de cambios sin guardar**: compara el proyecto con su último estado guardado, de modo
  que al deshacer hasta ese estado desaparece el punto de "sin guardar".

### Rendimiento
- **Renderizado en GPU**: OpenGL (moderngl) renderiza los fotogramas con supermuestreo 2× y los envía
  en flujo a ffmpeg sin archivos temporales.
- **Un único conjunto de shaders** (`shared/shaders/`) para la vista previa WebGL2 y la exportación,
  de modo que la vista previa coincide con el MP4 (con pruebas de paridad).
- **Trabajos de exportación en segundo plano** con progreso por WebSocket; el estudio sigue siendo
  utilizable durante una exportación.
- **Línea de tiempo fluida**: la forma de onda se dibuja en un canvas a partir de una pirámide de
  picos precalculada, así que el zoom va fluido incluso con canciones largas.
- **Planificación de cortes**: programación dinámica compilada con Numba.
- **Reutilización de bibliotecas CUDA**: onnxruntime-gpu usa las bibliotecas CUDA/cuDNN que vienen
  con PyTorch, así que no hace falta instalar el CUDA Toolkit por separado.

### Modularidad y licencias
- **Registro de plugins**: cada algoritmo/modelo es un proveedor dentro de una ranura con una cadena
  ordenada de alternativas; puedes cambiar cualquiera de ellos en directo desde la interfaz o con
  `--override`.
- **Filtro de licencias**: el perfil predeterminado `permissive` solo permite proveedores con
  licencias permisivas (MIT, Apache, BSD, ISC, LGPL). `personal` lo permite todo. El x264 de ffmpeg
  está permitido porque se ejecuta como un programa independiente que instalaste tú; no forma parte
  de BeatFrame y no afecta a la licencia de tus vídeos.
- **Esquemas como contratos**: las etapas solo intercambian documentos Pydantic v2, y los tipos de
  la interfaz los reflejan.

---

<a id="requirements-and-installation"></a>
## Requisitos e instalación

<a id="what-you-need"></a>
### Qué necesitas
| Requisito | Notas |
|---|---|
| Windows 10 u 11 | Linux/macOS sin probar. |
| [uv](https://docs.astral.sh/uv/) | Gestor de paquetes de Python. Instala Python 3.12 por ti. `winget install astral-sh.uv` |
| [Node.js](https://nodejs.org/) 18+ | Compila la interfaz del estudio. `winget install OpenJS.NodeJS.LTS` |
| ffmpeg en el `PATH` | Decodificación de audio y codificación MP4. `winget install Gyan.FFmpeg` y después abre una terminal nueva. |
| Controlador gráfico con OpenGL 3.3 | Cualquier GPU Intel / AMD / NVIDIA. Se usa para el renderizado. |
| Microsoft Edge WebView2 | La ventana de escritorio. Incluido en Windows 11. |
| GPU NVIDIA (opcional) | Ejecuta los modelos de IA en la GPU (CUDA). Cualquier controlador reciente. |

### Instalación
Desde la raíz del repositorio:
```powershell
# 1. Motor de Python
cd engine
uv sync --extra dev                                   # motor principal + herramientas de prueba/análisis

# 2. Elige UNA opción de IA (recomendado; la aplicación también funciona sin ella):
uv sync --extra dev --extra ai-cuda --extra ai-torch  # GPU NVIDIA: modelos de IA en la GPU (~3 GB)
uv sync --extra dev --extra ai-onnx --extra ai-torch  # sin GPU NVIDIA: los mismos modelos en la CPU

# 3. Interfaz del estudio
cd ..\ui
npm install
npm run build                                         # la aplicación de escritorio usa ui/dist
```

Los pesos de los modelos de IA se descargan automáticamente la primera vez que se usan (consulta
[Modelos](#models)). Para descargarlos por adelantado:
```powershell
cd engine
uv run beatframe models --download all
```

Para ver qué se ha detectado y qué algoritmos están disponibles:
```powershell
uv run beatframe plugins
```

---

<a id="using-the-desktop-studio"></a>
## Uso del estudio de escritorio
```powershell
cd engine
uv run app.py
```
1. Añade fotos (archivos o una carpeta entera) y una canción, elige el formato de vídeo y pulsa
   **Make It**. También puedes pulsar **Try the demo project** (probar el proyecto de demostración) o
   **Open project…** para continuar uno guardado.
2. Mira la vista previa, ajusta el estilo (ritmo / movimiento / transiciones / formato), arrastra
   cortes en la línea de tiempo y haz doble clic en una foto para editar su movimiento de inicio/fin.
3. Usa **Save** (Ctrl+S) para guardar en un archivo `.beatframe` cuando quieras.
4. **Export**: renderiza un MP4 o exporta un paquete para DaVinci Resolve.

Para desarrollar la interfaz, ejecuta `npm run dev` en `ui/` (Vite en el puerto 5173) con la API del
motor en el puerto 8000. Consulta [Desarrollo](#development).

---

<a id="command-line-usage-sample-commands"></a>
## Uso por línea de comandos (comandos de ejemplo)

Todos los comandos se ejecutan desde `engine/`:

```powershell
# Crear un proyecto + MP4 (hardware y perfil detectados automáticamente)
uv run beatframe make D:\Photos\Trip D:\Music\song.mp3 --mp4 trip.mp4

# Vídeo vertical para Reels/TikTok, ritmo enérgico, transiciones contundentes
uv run beatframe make D:\Photos\Trip D:\Music\song.mp3 --aspect 9:16 `
  --pace energetic --transitions punchy --mp4 trip_vertical.mp4

# Vídeo cuadrado a 30 fps, movimiento sutil, otra variación (semilla)
uv run beatframe make D:\Photos\Trip D:\Music\song.mp3 --aspect 1:1 --fps 30 `
  --movement subtle --seed 7 --mp4 trip_square.mp4

# Resolución personalizada
uv run beatframe make D:\Photos\Trip D:\Music\song.mp3 --width 2560 --height 1440 --mp4 trip_1440p.mp4

# Exportar también un paquete de DaVinci Resolve y guardar el JSON del proyecto en otro lugar
uv run beatframe make D:\Photos\Trip D:\Music\song.mp3 --resolve trip_resolve --project trip.json

# Elegir un perfil de motor: auto (predeterminado) | full_gpu | lite_cpu | fast_dev
uv run beatframe make D:\Photos\Trip D:\Music\song.mp3 --profile lite_cpu --mp4 trip.mp4

# Cambiar cualquier algoritmo o modelo con --override slot.path=valor
uv run beatframe make D:\Photos\Trip D:\Music\song.mp3 `
  --override planner.cut_planner.provider=greedy_beat_snap `
  --override output.nle_exporter.provider=fcpxml_a2_transform --resolve trip_resolve_a2

# Forzar la codificación por CPU, o un x264 más lento y de mayor calidad
uv run beatframe make D:\Photos\Trip D:\Music\song.mp3 `
  --override output.encoder.provider=ffmpeg_x264 --override output.encoder.crf=16 --mp4 trip_hq.mp4

# Usar un modelo local de visión y lenguaje (Ollama) para descripciones/sujetos de las fotos
#   (define BEATFRAME_VLM_API_KEY solo si el servidor necesita una clave)
uv run beatframe make D:\Photos\Trip D:\Music\song.mp3 `
  --override vision.vlm_grounder.provider=http_vlm `
  --override vision.vlm_grounder.base_url=http://127.0.0.1:11434/v1 `
  --override vision.vlm_grounder.model=qwen3-vl:4b --mp4 trip.mp4

# Comparar dos configuraciones (A/B) con las mismas entradas (número de cortes, ritmo, tiempos)
uv run beatframe bench D:\Photos\Trip D:\Music\song.mp3 --a full_gpu --b lite_cpu
uv run beatframe bench D:\Photos\Trip D:\Music\song.mp3 `
  --override-b planner.cut_planner.provider=greedy_beat_snap

# Comprobar que los cortes de un MP4 renderizado caen en los pulsos planificados
uv run beatframe audit trip.mp4 project.json

# Consultar algoritmos, perfiles y modelos
uv run beatframe plugins
uv run beatframe profiles
uv run beatframe models
uv run beatframe models --download birefnet_lite

# Exportar el JSON Schema del proyecto (usado para los tipos TypeScript de la interfaz)
uv run beatframe schema-export --out project.schema.json
```

Opciones de `make`: `--project/-o` (JSON del proyecto, predeterminado `project.json`), `--mp4`,
`--resolve`, `--profile/-p`, `--override` (repetible), `--pace`, `--movement`, `--transitions`,
`--fps` (predeterminado 60), `--aspect/-a` (16:9, 9:16, 1:1, 4:5), `--width` + `--height`, `--seed`.

---

<a id="dependencies"></a>
## Dependencias

### Herramientas del sistema
ffmpeg, un controlador de GPU con OpenGL 3.3 y WebView2 (consulta [Qué necesitas](#what-you-need)).

### Bibliotecas de Python (`engine/pyproject.toml`, instaladas con `uv sync`)
| Área | Bibliotecas |
|---|---|
| Núcleo / esquemas | pydantic, pyyaml, numpy, scipy |
| Audio y música | librosa, soundfile, pyloudnorm, numba |
| Imagen y visión | opencv-python, pillow, pillow-heif, scikit-image, scenedetect |
| Renderizado | moderngl (OpenGL) |
| Exportación | lxml (FCPXML) |
| Aplicación / API / CLI | fastapi, uvicorn, httpx, pywebview, typer, rich |

Extras opcionales (elige uno entre `ai-cuda` / `ai-onnx`):
| Extra | Instala | Para qué |
|---|---|---|
| `ai-cuda` | onnxruntime-gpu (versiones para CUDA 12) | Ejecuta BiRefNet en una GPU NVIDIA |
| `ai-onnx` | onnxruntime (CPU) | Ejecuta BiRefNet en la CPU |
| `ai-torch` | torch + torchaudio (versión CUDA 12.6 en Windows), beat-this, einops, rotary-embedding-torch, soxr | Rastreador de pulsos Beat This!; usa la GPU NVIDIA si existe |
| `dev` | pytest, hypothesis, ruff, pyright | Pruebas y análisis de código |

### Bibliotecas de la interfaz (`ui/package.json`, instaladas con `npm install`)
React 18, Mantine 7 (componentes), zustand (estado), Konva + react-konva (editor de encuadres de
inicio/fin), twgl.js (vista previa WebGL2), lucide-react (iconos), immer; compilado con Vite y
TypeScript, probado con Vitest.

<a id="models"></a>
### Modelos
Se descargan la primera vez que se usan en `%LOCALAPPDATA%\BeatFrame\models` (listados en
`models/manifest.json`):
| Modelo | Uso | Tamaño | Licencia | Requiere |
|---|---|---|---|---|
| YuNet (`opencv_yunet`) | Detección de caras | 0,2 MB | MIT | instalación básica |
| BiRefNet-lite ONNX (`birefnet_lite`) | Segmentación de sujeto / prominencia | 224 MB | MIT | `ai-cuda` o `ai-onnx`; lo usa `full_gpu` |
| Beat This! `final0` | Detección de pulsos / tiempos fuertes | 77 MB | MIT | `ai-torch` (se guarda en la caché de torch hub) |
| Beat This! `small0` | Rastreador de pulsos más pequeño | 8,5 MB | MIT | `ai-torch` |

Sin estos modelos, BeatFrame recurre a los algoritmos integrados (detección de pulsos con librosa,
caras con OpenCV Haar, prominencia por residuo espectral), así que siempre funciona sin conexión.

---

<a id="architecture"></a>
## Arquitectura

Cada modelo de IA y cada algoritmo de planificación está detrás de una ranura tipada en
`beatframe.core.registry.StageRegistry`. Las ranuras solo intercambian datos mediante esquemas
Pydantic v2 (`MusicMap`, `ImageAnalysis`, `FitReport`, `ProjectDocument`). Cada ranura tiene una
cadena ordenada de alternativas filtrada por hardware y perfil de licencias (`permissive` / `personal`).

- **Perfiles**: `configs/profiles/full_gpu.yaml`, `lite_cpu.yaml`, `fast_dev.yaml`, más el perfil
  virtual `auto`.
- **Caché de etapas**: SQLite + JSON, indexada por hash del recurso, etapa, proveedor, versión y
  configuración. Cambiar un algoritmo solo vuelve a ejecutar esa etapa.
- **Shaders GLSL compartidos**: `shared/shaders/` alimentan tanto la vista previa WebGL2 como la
  exportación con moderngl, así que la vista previa coincide con el MP4.

| Grupo | Ranura | Proveedores (el predeterminado en `full_gpu` primero) |
|---|---|---|
| `music` | `decoder` | `ffmpeg_canonical_wav` |
| `music` | `beat_tracker` | `beat_this`, `librosa_plp` |
| `music` | `section_segmenter` | `repetition_chorus`, `librosa_laplacian`, `fixed_phrase_grid` |
| `music` | `intensity_model` | `two_level_lra`, `rms_normalized` |
| `music` | `clarity_gate` | `peak_ibi_stability`, `always_beat` |
| `vision` | `face_detector` | `opencv_yunet`, `opencv_haar_fallback` |
| `vision` | `saliency_detector` | `birefnet_lite`, `opencv_spectral_residual` |
| `vision` | `object_detector` | `null` (marcador de posición) |
| `vision` | `vlm_grounder` | `null`, `http_vlm` |
| `vision` | `quality_scorer` | `cv_quality_v1` |
| `planner` | `fit_advisor` | `integral_dstar`, `fixed_bpm_heuristic` |
| `planner` | `cut_planner` | `dp_beat_hierarchy`, `greedy_beat_snap`, `flow_mode_planner` |
| `planner` | `framing_planner` | `archetype_rule_v1`, `static_center` |
| `planner` | `transition_planner` | `loudness_adaptive`, `style_intensity_matrix`, `cuts_only` |
| `output` | `renderer` | `moderngl_glsl` |
| `output` | `encoder` | `ffmpeg_nvenc`, `ffmpeg_amf`, `ffmpeg_qsv`, `ffmpeg_x264` |
| `output` | `nle_exporter` | `fcpxml_a1_pan_rect`, `fcpxml_a2_transform`, `resolve_baked` |

Estructura del repositorio: `engine/` (paquete de Python `beatframe`, servidor API, CLI, shell de
escritorio), `ui/` (estudio en React), `configs/profiles/`, `shared/shaders/`, `models/manifest.json`.

---

<a id="development"></a>
## Desarrollo
```powershell
cd engine
uv run pytest                    # pruebas del motor (unitarias + basadas en propiedades)
uv run ruff check . ; uv run ruff format .
uv run pyright

cd ..\ui
npm test                         # pruebas de la interfaz (Vitest)
npm run dev                      # servidor de desarrollo Vite en :5173 (redirige /api a 127.0.0.1:8000)
```
Los cambios en la interfaz solo aparecen en la aplicación de escritorio después de `npm run build`.

---

<a id="license"></a>
## Licencia

MIT; consulta [LICENSE](LICENSE). Los modelos de IA opcionales se descargan en tiempo de ejecución
desde sus editores y mantienen sus propias licencias (MIT). ffmpeg (incluido su codificador x264,
con licencia GPL) lo instala el usuario por separado, se ejecuta como un programa independiente y no
se distribuye con este proyecto.
