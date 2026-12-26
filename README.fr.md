# BeatFrame : studio vidéo IA, des photos à la musique (POC / MVP)

[English](README.md) | [简体中文](README.zh-CN.md) | [日本語](README.ja.md) | [Español](README.es.md) | **Français**

> Ceci est une traduction du [README.md](README.md) anglais et peut être en retard sur celui-ci. En cas de différence, la version anglaise fait foi.

BeatFrame transforme un ensemble de photos et une chanson en diaporama vidéo synchronisé sur le
rythme. Il détecte les temps, les sections et l'énergie de la chanson, repère les visages et les
sujets de chaque photo, puis planifie les coupes, les mouvements Ken Burns (panoramique/zoom) et
les transitions en fonction de la musique. Vous pouvez ensuite tout ajuster dans un studio de bureau
et exporter un MP4 ou une timeline DaVinci Resolve modifiable.

Tout s'exécute localement sur votre PC (Windows 10/11). Aucun compte ni service cloud n'est nécessaire.

- [Fonctionnalités](#features)
- [Caractéristiques techniques](#technical-features)
- [Configuration requise et installation](#requirements-and-installation)
- [Utiliser le studio de bureau](#using-the-desktop-studio)
- [Ligne de commande (exemples)](#command-line-usage-sample-commands)
- [Dépendances](#dependencies)
- [Architecture](#architecture)
- [Développement](#development)
- [Licence](#license)

---

<a id="features"></a>
## Fonctionnalités

### Analyse musicale
- **Détection des temps et des temps forts** : suiveur neuronal Beat This! (GPU ou CPU), avec
  librosa en solution de repli.
- **Structure du morceau** : intro / couplet / refrain / pont / outro, détectés par répétition
  (fonctionne aussi sur des morceaux très compressés au mastering). Les refrains sont montés plus vite.
- **Courbe d'énergie** : une intensité indépendante du volume (calme / moyenne / forte) détermine la
  densité des coupes.
- **Mode rythme ou mode flux** : les morceaux sans pulsation nette (ambient, classique) passent
  automatiquement à un découpage par phrases, en mode « flux ».
- **Rognage automatique** : le silence au début et à la fin du morceau est ignoré ; vous pouvez
  choisir n'importe quelle partie du morceau (5 s minimum) avec un fondu de sortie.
- **Formats** : MP3, WAV, FLAC, M4A et tout autre format que ffmpeg sait décoder.

### Analyse des photos
- **Détection des visages** : YuNet (ONNX), avec OpenCV Haar en solution de repli.
- **Détection du sujet / de la saillance** : segmentation BiRefNet-lite (GPU), avec une solution de
  repli rapide par résidu spectral d'OpenCV.
- **Note de qualité** : netteté et exposition, pour classer les photos.
- **Localisation VLM optionnelle** : envoie les photos à n'importe quel modèle de vision compatible
  OpenAI (Ollama, vLLM, Qwen-VL, OpenAI, Gemini) pour obtenir légendes et cadres des sujets.
- **Formats** : JPG, PNG, HEIC/HEIF, TIFF, WebP, BMP. L'orientation EXIF est respectée et les photos
  peuvent être triées par date de prise de vue.

### Planification automatique
- **Conseiller d'adéquation** : vérifie que le nombre de photos convient à la durée du morceau et
  propose des corrections en un clic (rogner le morceau, ralentir / accélérer le rythme, retirer les
  photos les plus faibles, tout garder).
- **Planificateur de coupes** : programmation dynamique sur la hiérarchie rythmique (temps forts,
  temps, accents). Les coupes tombent sur les temps forts : plus rapides dans les passages intenses,
  plus lentes dans les passages calmes.
- **Cadrage Ken Burns qui protège les visages** : des rectangles de début/fin de panoramique et de
  zoom qui gardent visages et sujets dans le cadre, calibrés sur des montages faits à la main dans
  muvee Reveal.
- **Transitions choisies d'après la musique** : fondus enchaînés ou fondus au blanc selon le volume,
  et flashs à l'entrée des refrains.
- **Styles** : rythme (auto / posé / équilibré / énergique), mouvement (subtil / normal /
  spectaculaire), transitions (douces / mixtes / percutantes / coupes franches seulement), et une
  graine pour générer d'autres variantes.

### Studio de bureau (montage)
- **Aperçu WebGL2 en direct**, rendu avec les mêmes shaders que le MP4 final.
- **Timeline musicale zoomable** : bandes de sections, ruban d'énergie, forme d'onde avec grille des
  temps, règle temporelle. Zoom avec +/- ou la molette de la souris ; défilement avec Maj+molette ou
  la barre de vue d'ensemble.
- **Montage roulant (roll)** : faites glisser une coupe entre deux photos ; elle s'aligne sur les
  temps (maintenez Alt pour la déplacer librement).
- **Éditeur de mouvement début/fin** : déplacez et redimensionnez les cadres de début et de fin de
  chaque photo, échangez-les, parcourez les suggestions de l'IA, choisissez l'accélération
  (linéaire / ease in / ease out / ease in-out) ou réglez la photo sur Auto, Manual (manuel) ou
  No motion (sans mouvement). Comprend une pellicule de vignettes et la navigation avec ←/→.
- **Transitions par photo** : 11 types (coupe franche, fondu enchaîné, fondu au noir, fondu au blanc,
  flash, volet gauche/droite, poussée gauche/droite, traversée en zoom, iris), avec durée réglable,
  « Auto » (d'après la musique) et « appliquer à toutes ».
- **Bac à photos** : ajoutez, supprimez et faites glisser les photos pour les réordonner, ou classez-
  les par date, nom de fichier ou au hasard. La vidéo est recoupée automatiquement et vos
  modifications suivent leur photo.
- **Glisser-déposer** : déposez des photos ou des dossiers depuis l'Explorateur entre deux photos pour
  les insérer à cet endroit. Seules les nouvelles photos sont analysées.
- **Changer de morceau** : choisissez un autre morceau ou déposez-le sur la fenêtre. La vidéo est
  redécoupée sans réanalyser les photos, et vos modifications verrouillées sont conservées.
- **Plage du morceau** : choisissez la partie du morceau à utiliser.
- **Formats de sortie** : 16:9 (1920×1080), 9:16 vertical (1080×1920), 1:1 (1080×1080),
  4:5 (1080×1350), ou une taille personnalisée en ligne de commande.
- **Panneau Algorithms & AI** : remplacez en direct n'importe quel algorithme ou modèle d'IA (voir
  [Architecture](#architecture)).
- **Annuler / rétablir** pour chaque modification.
- **Enregistrer / ouvrir des projets** (Ctrl+S, Ctrl+Maj+S, Ctrl+O) : un seul fichier
  `MyTrip.beatframe` (un zip) contient la timeline et toutes les modifications, l'analyse du morceau
  et des photos, ainsi que l'historique d'annulation ; rien n'est réanalysé à la réouverture. Les
  photos et le morceau sont liés, pas copiés ; les fichiers déplacés sont retrouvés s'ils se trouvent
  à côté du fichier de projet.

### Export
- **MP4 (H.264 + AAC)** : rendu sur le GPU via OpenGL avec suréchantillonnage 2×, encodé avec
  NVIDIA NVENC, AMD AMF ou Intel Quick Sync quand ils sont disponibles, sinon avec x264 sur le CPU.
  S'exécute en arrière-plan avec une barre de progression, et vous pouvez continuer à monter.
- **DaVinci Resolve** : timelines FCPXML modifiables (voie A1 : rectangles de panoramique Dynamic
  Zoom, ou voie A2 : Transform avec images clés), ou clips ProRes 422 HQ rendus à l'identique avec
  une timeline. Les transitions que Resolve ne sait pas reproduire ne sont intégrées qu'au MP4.
- **Audit de synchronisation** : vérifie que les coupes visuelles d'un MP4 rendu correspondent aux
  temps planifiés.

---

<a id="technical-features"></a>
## Caractéristiques techniques

### Détection automatique GPU / CPU
Au démarrage (en arrière-plan), le moteur examine le matériel une fois et mémorise le résultat :
- **Cartes graphiques** d'après Windows (NVIDIA / AMD / Intel). Les adaptateurs logiciels comme
  « Microsoft Basic Display » ou le Bureau à distance ne comptent pas comme GPU.
- **CUDA** : PyTorch peut-il utiliser un GPU NVIDIA ?
- **ONNX Runtime** : quels fournisseurs d'exécution sont disponibles (CUDA, CPU).
- **Encodeurs vidéo matériels** : NVENC, AMF et Quick Sync sont chacun testés en encodant une vraie
  image avec exactement les réglages de l'export. Il ne suffit pas qu'ils soient compilés dans
  ffmpeg, car la plupart des versions Windows de ffmpeg incluent les trois, quel que soit votre GPU.

Le résultat s'affiche sous forme de badge sur l'écran d'accueil et dans le panneau Algorithms & AI
(survolez-le pour les détails), et il est renvoyé par `GET /api/health`. Si un GPU NVIDIA est présent
mais que les paquets d'IA GPU ne sont pas installés, le badge affiche la commande d'installation exacte.

### Le profil moteur `auto` (par défaut)
| Détecté | Profil | Modèles d'IA | Rendu |
|---|---|---|---|
| GPU NVIDIA avec les paquets CUDA | `full_gpu` | Beat This! + BiRefNet sur le GPU | Suréchantillonnage 2× |
| GPU NVIDIA sans ces paquets, AMD, Intel ou pas de GPU | `lite_cpu` | Modèles CPU (Beat This! sur CPU s'il est installé, saillance OpenCV) | 1× |

Vous pouvez toujours choisir `full_gpu`, `lite_cpu` ou `fast_dev` manuellement (dans l'interface ou
avec `--profile`). DirectML (IA sur GPU AMD/Intel) a été mesuré et n'apporte pas de vraie
accélération pour le modèle BiRefNet (4,8 s contre 5,0 s par photo sur le CPU) ; les GPU non NVIDIA
exécutent donc les modèles d'IA sur le CPU. Ils profitent quand même de l'encodage vidéo matériel.

### Bascule en cas de panne, étape par étape
| Étape | Premier choix | Repli | Quand |
|---|---|---|---|
| Encodeur vidéo | NVIDIA NVENC | AMD AMF → Intel Quick Sync → x264 sur CPU | l'encodage de test échoue ou l'encodeur est absent |
| Échec en cours d'export | l'encodeur GPU choisi | nouveau rendu et encodage avec x264 sur CPU | l'encodage GPU échoue en cours de route (p. ex. réinitialisation du pilote) |
| Détection des temps | Beat This! `final0` (CUDA, sinon CPU) | Beat This! `small0` → librosa PLP | torch/beat-this non installés ou modèle indisponible |
| Détection du sujet | BiRefNet-lite (CUDA, sinon ONNX sur CPU) | résidu spectral OpenCV | ONNX Runtime ou poids absents (les poids se téléchargent en arrière-plan) |
| Détection des visages | YuNet (ONNX via OpenCV) | cascade Haar OpenCV | impossible de télécharger le modèle (hors ligne) |
| Exécution ONNX | fournisseur d'exécution CUDA | fournisseur d'exécution CPU | bibliothèques CUDA impossibles à charger |
| Rythme | coupes calées sur les temps | découpage par phrases en mode « flux » | le morceau n'a pas de pulsation nette |
| Ouverture d'un projet | chemins enregistrés des photos/du morceau | les mêmes fichiers relatifs au fichier de projet | les médias ont été déplacés avec le projet |

Tous les replis sont automatiques. `uv run beatframe plugins` indique si chaque fournisseur est
disponible ou non, avec la raison (p. ex. « h264_amf unusable on this machine »).

### Fiabilité et sécurité des données
- **Cache d'étapes adressé par le contenu** (`%LOCALAPPDATA%\BeatFrame\cache`, SQLite + JSON) : les
  résultats sont indexés par empreinte du fichier, étape, fournisseur, version du fournisseur et
  réglages. Une replanification réutilise l'analyse, et changer un algorithme ne relance que cette étape.
- **Enregistrement atomique des projets** : écriture dans un fichier temporaire puis remplacement, si
  bien qu'un plantage pendant l'enregistrement ne corrompt jamais un projet existant. L'enregistrement
  refuse d'écraser des fichiers qui ne sont pas des projets BeatFrame.
- **Format de projet versionné** (`beatframe.bundle/1`) : les versions plus récentes inconnues sont
  refusées avec un message clair, et les projets enregistrés sous forme de dossiers par les versions
  précédentes s'ouvrent toujours.
- **Pas de replanification à l'ouverture** : un projet enregistré revient exactement tel qu'il a été
  enregistré, y compris les modifications manuelles et l'historique d'annulation. Les médias
  manquants sont signalés sans bloquer l'ouverture, et les caches effacés (images d'aperçu, audio
  décodé) sont reconstruits.
- **Téléchargements de modèles vérifiés** : contrôle SHA-256, téléchargement d'abord dans un fichier `.part`.
- **Vos modifications sont protégées** : les mouvements, transitions et coupes verrouillés survivent
  aux replanifications et suivent leur photo quand on ajoute, retire ou réordonne des photos.
- **Suivi des modifications non enregistrées** : le projet est comparé à son dernier état enregistré ;
  annuler jusqu'à cet état fait disparaître le point « non enregistré ».

### Performances
- **Rendu GPU** : OpenGL (moderngl) rend les images avec suréchantillonnage 2× et les transmet en flux
  à ffmpeg sans fichiers temporaires.
- **Un seul jeu de shaders** (`shared/shaders/`) pour l'aperçu WebGL2 et l'export : l'aperçu
  correspond au MP4 (testé).
- **Tâches d'export en arrière-plan** avec progression par WebSocket ; le studio reste utilisable
  pendant un export.
- **Timeline fluide** : la forme d'onde est dessinée sur un canvas à partir d'une pyramide de crêtes
  précalculée, si bien que le zoom reste fluide même sur de longs morceaux.
- **Planification des coupes** : programmation dynamique compilée avec Numba.
- **Réutilisation des bibliothèques CUDA** : onnxruntime-gpu utilise les bibliothèques CUDA/cuDNN
  fournies avec PyTorch ; inutile d'installer le CUDA Toolkit séparément.

### Modularité et licences
- **Registre de plugins** : chaque algorithme/modèle est un fournisseur placé dans un emplacement doté
  d'une chaîne de repli ordonnée ; vous pouvez remplacer n'importe lequel en direct depuis
  l'interface ou avec `--override`.
- **Filtre de licences** : le profil par défaut `permissive` n'autorise que les fournisseurs sous
  licence permissive (MIT, Apache, BSD, ISC, LGPL). `personal` autorise tout. Le x264 de ffmpeg est
  autorisé car il s'exécute comme un programme distinct que vous avez installé ; il ne fait pas partie
  de BeatFrame et n'affecte pas la licence de vos vidéos.
- **Schémas comme contrats** : les étapes n'échangent que des documents Pydantic v2, et les types de
  l'interface les reproduisent.

---

<a id="requirements-and-installation"></a>
## Configuration requise et installation

<a id="what-you-need"></a>
### Ce qu'il vous faut
| Prérequis | Remarques |
|---|---|
| Windows 10 ou 11 | Linux/macOS non testés. |
| [uv](https://docs.astral.sh/uv/) | Gestionnaire de paquets Python. Installe Python 3.12 pour vous. `winget install astral-sh.uv` |
| [Node.js](https://nodejs.org/) 18+ | Compile l'interface du studio. `winget install OpenJS.NodeJS.LTS` |
| ffmpeg dans le `PATH` | Décodage audio et encodage MP4. `winget install Gyan.FFmpeg`, puis ouvrez un nouveau terminal. |
| Pilote graphique avec OpenGL 3.3 | N'importe quel GPU Intel / AMD / NVIDIA. Sert au rendu. |
| Microsoft Edge WebView2 | La fenêtre de bureau. Inclus dans Windows 11. |
| GPU NVIDIA (facultatif) | Exécute les modèles d'IA sur le GPU (CUDA). Tout pilote récent convient. |

### Installation
Depuis la racine du dépôt :
```powershell
# 1. Moteur Python
cd engine
uv sync --extra dev                                   # moteur principal + outils de test/analyse

# 2. Choisissez UNE option d'IA (recommandé ; l'application fonctionne aussi sans) :
uv sync --extra dev --extra ai-cuda --extra ai-torch  # GPU NVIDIA : modèles d'IA sur le GPU (~3 Go)
uv sync --extra dev --extra ai-onnx --extra ai-torch  # sans GPU NVIDIA : mêmes modèles sur le CPU

# 3. Interface du studio
cd ..\ui
npm install
npm run build                                         # l'application de bureau sert ui/dist
```

Les poids des modèles d'IA sont téléchargés automatiquement à la première utilisation (voir
[Modèles](#models)). Pour les récupérer à l'avance :
```powershell
cd engine
uv run beatframe models --download all
```

Pour voir ce qui a été détecté et quels algorithmes sont disponibles :
```powershell
uv run beatframe plugins
```

---

<a id="using-the-desktop-studio"></a>
## Utiliser le studio de bureau
```powershell
cd engine
uv run app.py
```
1. Ajoutez des photos (fichiers ou dossier entier) et un morceau, choisissez le format vidéo, puis
   cliquez sur **Make It**. Ou cliquez sur **Try the demo project** (essayer le projet de démonstration),
   ou sur **Open project…** pour reprendre un projet enregistré.
2. Regardez l'aperçu, ajustez le style (rythme / mouvement / transitions / format), faites glisser les
   coupes sur la timeline et double-cliquez sur une photo pour modifier son mouvement de début/fin.
3. **Save** (Ctrl+S) enregistre dans un fichier `.beatframe` quand vous le souhaitez.
4. **Export** : rendez un MP4 ou exportez un paquet DaVinci Resolve.

Pour développer l'interface, lancez `npm run dev` dans `ui/` (Vite sur le port 5173) avec l'API du
moteur sur le port 8000. Voir [Développement](#development).

---

<a id="command-line-usage-sample-commands"></a>
## Ligne de commande (exemples)

Toutes les commandes s'exécutent depuis `engine/` :

```powershell
# Créer un projet + MP4 (matériel et profil détectés automatiquement)
uv run beatframe make D:\Photos\Trip D:\Music\song.mp3 --mp4 trip.mp4

# Vidéo verticale pour Reels/TikTok, rythme énergique, transitions percutantes
uv run beatframe make D:\Photos\Trip D:\Music\song.mp3 --aspect 9:16 `
  --pace energetic --transitions punchy --mp4 trip_vertical.mp4

# Vidéo carrée à 30 i/s, mouvement subtil, autre variante (graine)
uv run beatframe make D:\Photos\Trip D:\Music\song.mp3 --aspect 1:1 --fps 30 `
  --movement subtle --seed 7 --mp4 trip_square.mp4

# Résolution personnalisée
uv run beatframe make D:\Photos\Trip D:\Music\song.mp3 --width 2560 --height 1440 --mp4 trip_1440p.mp4

# Exporter aussi un paquet DaVinci Resolve et enregistrer le JSON du projet ailleurs
uv run beatframe make D:\Photos\Trip D:\Music\song.mp3 --resolve trip_resolve --project trip.json

# Choisir un profil moteur : auto (par défaut) | full_gpu | lite_cpu | fast_dev
uv run beatframe make D:\Photos\Trip D:\Music\song.mp3 --profile lite_cpu --mp4 trip.mp4

# Remplacer n'importe quel algorithme ou modèle avec --override slot.path=valeur
uv run beatframe make D:\Photos\Trip D:\Music\song.mp3 `
  --override planner.cut_planner.provider=greedy_beat_snap `
  --override output.nle_exporter.provider=fcpxml_a2_transform --resolve trip_resolve_a2

# Forcer l'encodage CPU, ou un x264 plus lent et de meilleure qualité
uv run beatframe make D:\Photos\Trip D:\Music\song.mp3 `
  --override output.encoder.provider=ffmpeg_x264 --override output.encoder.crf=16 --mp4 trip_hq.mp4

# Utiliser un modèle vision-langage local (Ollama) pour les légendes/sujets des photos
#   (définissez BEATFRAME_VLM_API_KEY uniquement si le serveur exige une clé)
uv run beatframe make D:\Photos\Trip D:\Music\song.mp3 `
  --override vision.vlm_grounder.provider=http_vlm `
  --override vision.vlm_grounder.base_url=http://127.0.0.1:11434/v1 `
  --override vision.vlm_grounder.model=qwen3-vl:4b --mp4 trip.mp4

# Comparer deux configurations (A/B) sur les mêmes entrées (nombre de coupes, rythme, durées)
uv run beatframe bench D:\Photos\Trip D:\Music\song.mp3 --a full_gpu --b lite_cpu
uv run beatframe bench D:\Photos\Trip D:\Music\song.mp3 `
  --override-b planner.cut_planner.provider=greedy_beat_snap

# Vérifier que les coupes d'un MP4 rendu tombent sur les temps planifiés
uv run beatframe audit trip.mp4 project.json

# Consulter les algorithmes, profils et modèles
uv run beatframe plugins
uv run beatframe profiles
uv run beatframe models
uv run beatframe models --download birefnet_lite

# Exporter le JSON Schema du projet (utilisé pour les types TypeScript de l'interface)
uv run beatframe schema-export --out project.schema.json
```

Options de `make` : `--project/-o` (JSON du projet, par défaut `project.json`), `--mp4`, `--resolve`,
`--profile/-p`, `--override` (répétable), `--pace`, `--movement`, `--transitions`, `--fps`
(par défaut 60), `--aspect/-a` (16:9, 9:16, 1:1, 4:5), `--width` + `--height`, `--seed`.

---

<a id="dependencies"></a>
## Dépendances

### Outils système
ffmpeg, un pilote GPU avec OpenGL 3.3 et WebView2 (voir [Ce qu'il vous faut](#what-you-need)).

### Bibliothèques Python (`engine/pyproject.toml`, installées par `uv sync`)
| Domaine | Bibliothèques |
|---|---|
| Cœur / schémas | pydantic, pyyaml, numpy, scipy |
| Audio et musique | librosa, soundfile, pyloudnorm, numba |
| Images et vision | opencv-python, pillow, pillow-heif, scikit-image, scenedetect |
| Rendu | moderngl (OpenGL) |
| Export | lxml (FCPXML) |
| Application / API / CLI | fastapi, uvicorn, httpx, pywebview, typer, rich |

Extras facultatifs (choisissez l'un de `ai-cuda` / `ai-onnx`) :
| Extra | Installe | Rôle |
|---|---|---|
| `ai-cuda` | onnxruntime-gpu (versions CUDA 12) | Exécute BiRefNet sur un GPU NVIDIA |
| `ai-onnx` | onnxruntime (CPU) | Exécute BiRefNet sur le CPU |
| `ai-torch` | torch + torchaudio (version CUDA 12.6 sous Windows), beat-this, einops, rotary-embedding-torch, soxr | Suiveur de temps Beat This! ; utilise le GPU NVIDIA s'il existe |
| `dev` | pytest, hypothesis, ruff, pyright | Tests et analyse du code |

### Bibliothèques de l'interface (`ui/package.json`, installées par `npm install`)
React 18, Mantine 7 (composants), zustand (état), Konva + react-konva (éditeur de cadres début/fin),
twgl.js (aperçu WebGL2), lucide-react (icônes), immer ; compilé avec Vite et TypeScript, testé avec
Vitest.

<a id="models"></a>
### Modèles
Téléchargés à la première utilisation dans `%LOCALAPPDATA%\BeatFrame\models` (listés dans
`models/manifest.json`) :
| Modèle | Usage | Taille | Licence | Nécessite |
|---|---|---|---|---|
| YuNet (`opencv_yunet`) | Détection des visages | 0,2 Mo | MIT | installation de base |
| BiRefNet-lite ONNX (`birefnet_lite`) | Segmentation sujet / saillance | 224 Mo | MIT | `ai-cuda` ou `ai-onnx` ; utilisé par `full_gpu` |
| Beat This! `final0` | Détection des temps / temps forts | 77 Mo | MIT | `ai-torch` (stocké dans le cache torch hub) |
| Beat This! `small0` | Suiveur de temps plus léger | 8,5 Mo | MIT | `ai-torch` |

Sans ces modèles, BeatFrame se rabat sur les algorithmes intégrés (détection des temps par librosa,
visages par OpenCV Haar, saillance par résidu spectral) ; il fonctionne donc toujours hors ligne.

---

<a id="architecture"></a>
## Architecture

Chaque modèle d'IA et chaque algorithme de planification se trouve derrière un emplacement typé de
`beatframe.core.registry.StageRegistry`. Les emplacements n'échangent des données que via des schémas
Pydantic v2 (`MusicMap`, `ImageAnalysis`, `FitReport`, `ProjectDocument`). Chaque emplacement possède
une chaîne de repli ordonnée, filtrée selon le matériel et le profil de licences (`permissive` / `personal`).

- **Profils** : `configs/profiles/full_gpu.yaml`, `lite_cpu.yaml`, `fast_dev.yaml`, plus le profil
  virtuel `auto`.
- **Cache d'étapes** : SQLite + JSON, indexé par empreinte du média, étape, fournisseur, version et
  configuration. Changer un algorithme ne relance que cette étape.
- **Shaders GLSL partagés** : `shared/shaders/` pilotent à la fois l'aperçu WebGL2 et l'export
  moderngl, si bien que l'aperçu correspond au MP4.

| Groupe | Emplacement | Fournisseurs (celui par défaut dans `full_gpu` en premier) |
|---|---|---|
| `music` | `decoder` | `ffmpeg_canonical_wav` |
| `music` | `beat_tracker` | `beat_this`, `librosa_plp` |
| `music` | `section_segmenter` | `repetition_chorus`, `librosa_laplacian`, `fixed_phrase_grid` |
| `music` | `intensity_model` | `two_level_lra`, `rms_normalized` |
| `music` | `clarity_gate` | `peak_ibi_stability`, `always_beat` |
| `vision` | `face_detector` | `opencv_yunet`, `opencv_haar_fallback` |
| `vision` | `saliency_detector` | `birefnet_lite`, `opencv_spectral_residual` |
| `vision` | `object_detector` | `null` (emplacement réservé) |
| `vision` | `vlm_grounder` | `null`, `http_vlm` |
| `vision` | `quality_scorer` | `cv_quality_v1` |
| `planner` | `fit_advisor` | `integral_dstar`, `fixed_bpm_heuristic` |
| `planner` | `cut_planner` | `dp_beat_hierarchy`, `greedy_beat_snap`, `flow_mode_planner` |
| `planner` | `framing_planner` | `archetype_rule_v1`, `static_center` |
| `planner` | `transition_planner` | `loudness_adaptive`, `style_intensity_matrix`, `cuts_only` |
| `output` | `renderer` | `moderngl_glsl` |
| `output` | `encoder` | `ffmpeg_nvenc`, `ffmpeg_amf`, `ffmpeg_qsv`, `ffmpeg_x264` |
| `output` | `nle_exporter` | `fcpxml_a1_pan_rect`, `fcpxml_a2_transform`, `resolve_baked` |

Organisation du dépôt : `engine/` (paquet Python `beatframe`, serveur API, CLI, shell de bureau),
`ui/` (studio React), `configs/profiles/`, `shared/shaders/`, `models/manifest.json`.

---

<a id="development"></a>
## Développement
```powershell
cd engine
uv run pytest                    # tests du moteur (unitaires + basés sur les propriétés)
uv run ruff check . ; uv run ruff format .
uv run pyright

cd ..\ui
npm test                         # tests de l'interface (Vitest)
npm run dev                      # serveur de développement Vite sur :5173 (relaie /api vers 127.0.0.1:8000)
```
Les modifications de l'interface n'apparaissent dans l'application de bureau qu'après `npm run build`.

---

<a id="license"></a>
## Licence

MIT, voir [LICENSE](LICENSE). Les modèles d'IA facultatifs sont téléchargés à l'exécution depuis
leurs éditeurs et conservent leurs propres licences (MIT). ffmpeg (y compris son encodeur x264 sous
licence GPL) est installé séparément par l'utilisateur, s'exécute comme un programme distinct et
n'est pas distribué avec ce projet.
