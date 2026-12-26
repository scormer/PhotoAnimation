# BeatFrame：AI 写真×音楽ビデオスタジオ（POC / MVP）

[English](README.md) | [简体中文](README.zh-CN.md) | **日本語** | [Español](README.es.md) | [Français](README.fr.md)

> この文書は英語版 [README.md](README.md) の翻訳です。更新が遅れている場合があります。内容が異なる場合は英語版を優先してください。

BeatFrame は、写真のセットと 1 曲の音楽から、ビートに同期したスライドショー動画を作成します。
曲のビート・セクション・エネルギーを解析し、各写真の顔と被写体を検出して、音楽に合わせてカット、
Ken Burns のパン／ズーム、トランジションを自動で計画します。その後デスクトップスタジオですべてを
細かく調整し、MP4 または編集可能な DaVinci Resolve タイムラインとして書き出せます。

すべて PC 上でローカルに動作します（Windows 10/11）。アカウントやクラウドサービスは不要です。

- [機能](#features)
- [技術的な特長](#technical-features)
- [動作環境とインストール](#requirements-and-installation)
- [デスクトップスタジオの使い方](#using-the-desktop-studio)
- [コマンドラインの使い方（コマンド例）](#command-line-usage-sample-commands)
- [依存関係](#dependencies)
- [アーキテクチャ](#architecture)
- [開発](#development)
- [ライセンス](#license)

---

<a id="features"></a>
## 機能

### 音楽解析
- **ビートとダウンビートの検出**：Beat This! ニューラルトラッカー（GPU または CPU）、
  フォールバックとして librosa。
- **曲の構成**：繰り返しパターンからイントロ／A メロ／サビ／ブリッジ／アウトロを検出（音圧の高い、
  強くマスタリングされた曲でも動作）。サビではカットのテンポが速くなります。
- **エネルギー曲線**：音量に依存しない強度（静か／中程度／激しい）でカットの密度を決定します。
- **ビートモードとフローモード**：はっきりしたビートのない曲（アンビエント、クラシック）は、
  フレーズ単位の「フロー」カットに自動で切り替わります。
- **自動トリム**：曲の最初と最後の無音をスキップ。曲の任意の範囲（最低 5 秒）をフェードアウト付きで
  選べます。
- **対応形式**：MP3、WAV、FLAC、M4A、その他 ffmpeg でデコードできる形式。

### 写真解析
- **顔検出**：YuNet（ONNX）、フォールバックとして OpenCV Haar。
- **被写体／顕著性検出**：BiRefNet-lite によるセグメンテーション（GPU）、高速な OpenCV
  スペクトル残差法へのフォールバック付き。
- **品質スコア**：シャープネスと露出から写真をランク付け。
- **オプションの VLM グラウンディング**：OpenAI 互換の任意のビジョンモデル（Ollama、vLLM、
  Qwen-VL、OpenAI、Gemini）に写真を送り、キャプションと被写体の枠を取得。
- **対応形式**：JPG、PNG、HEIC/HEIF、TIFF、WebP、BMP。EXIF の向きに対応し、撮影日時で並べ替え可能。

### 自動プランニング
- **フィットアドバイザー**：写真の枚数が曲の長さに合っているかを確認し、ワンクリックの修正案
  （曲をトリム、テンポを緩める／速める、弱い写真を外す、すべて残す）を提示します。
- **カットプランナー**：ビート階層（ダウンビート、ビート、アクセント）上の動的計画法。カットは
  強いビートに合わせ、盛り上がる部分では速く、静かな部分では遅くなります。
- **顔を守る Ken Burns フレーミング**：開始／終了のパン・ズーム矩形が顔と被写体を常に画面内に保ちます。
  muvee Reveal の手作業による編集結果に合わせて調整済みです。
- **音楽に応じたトランジション**：音量に応じてディゾルブまたは白へのディップを選び、サビの入りで
  フラッシュします。
- **スタイル**：テンポ（自動／ゆったり／バランス／エネルギッシュ）、動き（控えめ／標準／ダイナミック）、
  トランジション（スムーズ／ミックス／パンチ／カットのみ）、別バリエーション用のシード値。

### デスクトップスタジオ（編集）
- 最終 MP4 と同じシェーダーで描画する**リアルタイム WebGL2 プレビュー**。
- **ズーム可能な音楽タイムライン**：セクション帯、エネルギーバー、ビートグリッド付き波形、時間ルーラー。
  +/- ボタンまたはマウスホイールでズーム、Shift+ホイールまたは全体表示スクロールバーでスクロール。
- **ロール編集**：2 枚の写真の間のカットをドラッグすると、ビートに吸着します（Alt キーで自由移動）。
- **開始／終了モーションエディター**：各写真の開始・終了フレームをドラッグやサイズ変更、入れ替え、
  AI 提案の切り替え、イージング（リニア／イーズイン／イーズアウト／イーズインアウト）の選択、
  または Auto（自動）・Manual（手動）・No motion（動きなし）の設定ができます。フィルムストリップと
  ←/→ ナビゲーション付き。
- **写真ごとのトランジション**：11 種類（カット、ディゾルブ、黒へのディップ、白へのディップ、
  フラッシュ、左／右ワイプ、左／右プッシュ、ズームスルー、アイリス）。長さの調整、「Auto」
  （音楽から自動選択）、「すべてに適用」が可能です。
- **写真ビン**：写真の追加・削除・ドラッグでの並べ替え、または日付・ファイル名・シャッフルで整列。
  動画は自動で再カットされ、編集内容は対応する写真に付いていきます。
- **ドラッグ＆ドロップ**：エクスプローラーから写真やフォルダーを写真の間にドロップすると、その位置に
  挿入されます。解析されるのは新しい写真だけです。
- **曲の変更**：別の曲を選ぶか、ウィンドウにドロップします。写真を再解析せずに動画をカットし直し、
  ロックした編集は保持されます。
- **曲の範囲**：曲のどの部分を使うかを選択。
- **出力形式**：16:9（1920×1080）、9:16 縦長（1080×1920）、1:1（1080×1080）、
  4:5（1080×1350）、またはコマンドラインでカスタムサイズ。
- **Algorithms & AI パネル**：任意のアルゴリズムや AI モデルをその場で切り替え
  （[アーキテクチャ](#architecture)を参照）。
- すべての編集で**元に戻す／やり直し**が可能。
- **プロジェクトの保存／開く**（Ctrl+S、Ctrl+Shift+S、Ctrl+O）：1 つの `MyTrip.beatframe` ファイル
  （zip）にタイムラインとすべての編集、曲と写真の解析結果、元に戻す履歴が入っているため、開き直しても
  再解析は不要です。写真と曲はコピーではなくリンクとして参照され、移動したファイルもプロジェクト
  ファイルと同じ場所にあれば再び見つかります。

### 書き出し
- **MP4（H.264 + AAC）**：OpenGL により GPU 上で 2× スーパーサンプリングして描画し、利用可能なら
  NVIDIA NVENC、AMD AMF、Intel Quick Sync で、そうでなければ CPU の x264 でエンコードします。
  進捗表示付きでバックグラウンド実行され、その間も編集を続けられます。
- **DaVinci Resolve**：編集可能な FCPXML タイムライン（パス A1：Dynamic Zoom のパン矩形、または
  パス A2：キーフレーム付き Transform）、または正確にベイクした ProRes 422 HQ クリップとタイムライン。
  Resolve で再現できないトランジションは MP4 にのみベイクされます。
- **同期チェック**：書き出した MP4 の映像上のカットが計画したビートと一致しているかを確認します。

---

<a id="technical-features"></a>
## 技術的な特長

### GPU / CPU の自動検出
エンジンは起動時（バックグラウンド）にハードウェアを一度だけ確認し、結果をキャッシュします：
- **グラフィックスカード**：Windows から取得（NVIDIA / AMD / Intel）。「Microsoft Basic Display」や
  リモートデスクトップなどのソフトウェアアダプターは GPU として扱いません。
- **CUDA**：PyTorch が NVIDIA GPU を使えるかどうか。
- **ONNX Runtime**：利用可能な実行プロバイダー（CUDA、CPU）。
- **ハードウェア動画エンコーダー**：NVENC、AMF、Quick Sync を、書き出し時とまったく同じ設定で実際に
  1 フレームをエンコードしてテストします。ffmpeg に組み込まれているだけでは不十分です。Windows 版
  ffmpeg の多くは、どの GPU を使っていても 3 種類すべてを含んでいるためです。

結果はスタート画面と Algorithms & AI パネルにバッジとして表示され（マウスを重ねると詳細を表示）、
`GET /api/health` でも報告されます。NVIDIA GPU があるのに GPU AI パッケージが未インストールの場合、
バッジに正確なインストールコマンドが表示されます。

### `auto` エンジンプロファイル（既定）
| 検出結果 | プロファイル | AI モデル | レンダリング |
|---|---|---|---|
| CUDA パッケージ導入済みの NVIDIA GPU | `full_gpu` | Beat This! + BiRefNet を GPU で実行 | 2× スーパーサンプリング |
| パッケージ未導入の NVIDIA GPU、AMD、Intel、または GPU なし | `lite_cpu` | CPU モデル（インストール済みなら Beat This! を CPU で、OpenCV の顕著性検出） | 1× |

`full_gpu`、`lite_cpu`、`fast_dev` はいつでも手動で選べます（UI または `--profile`）。
DirectML（AMD/Intel GPU での AI）を計測したところ、BiRefNet モデルでは実質的な高速化がありませんでした
（写真 1 枚あたり 4.8 秒、CPU では 5.0 秒）。そのため NVIDIA 以外の GPU では AI モデルを CPU で実行します。
ハードウェアによる動画エンコードは引き続き利用されます。

### フェイルオーバーの流れ
| 段階 | 第一候補 | フォールバック先 | 条件 |
|---|---|---|---|
| 動画エンコーダー | NVIDIA NVENC | AMD AMF → Intel Quick Sync → CPU x264 | テストエンコードの失敗、またはエンコーダーがない |
| 書き出し途中の失敗 | 選択された GPU エンコーダー | 再描画して CPU x264 でエンコード | GPU エンコードが途中で失敗（ドライバーのリセットなど） |
| ビート検出 | Beat This! `final0`（CUDA、なければ CPU） | Beat This! `small0` → librosa PLP | torch/beat-this が未インストール、またはモデルが使えない |
| 被写体検出 | BiRefNet-lite（CUDA、なければ CPU の ONNX） | OpenCV スペクトル残差法 | ONNX Runtime または重みがない（重みはバックグラウンドでダウンロード） |
| 顔検出 | YuNet（OpenCV 経由の ONNX） | OpenCV Haar カスケード | モデルをダウンロードできない（オフライン） |
| ONNX の実行 | CUDA 実行プロバイダー | CPU 実行プロバイダー | CUDA ライブラリを読み込めない |
| リズム | ビート同期カット | フレーズ単位の「フロー」カット | 曲にはっきりしたビートがない |
| プロジェクトを開く | 保存された写真／曲のパス | プロジェクトファイルからの相対位置にある同じファイル | メディアがプロジェクトと一緒に移動された |

フォールバックはすべて自動です。`uv run beatframe plugins` で、各プロバイダーが利用可能かどうかと
その理由（例：「h264_amf unusable on this machine」）を確認できます。

### 信頼性とデータの安全性
- **コンテンツアドレス方式のステージキャッシュ**（`%LOCALAPPDATA%\BeatFrame\cache`、SQLite + JSON）：
  結果はファイルハッシュ、ステージ、プロバイダー、プロバイダーのバージョン、設定をキーに保存されます。
  再プランニングでは解析結果を再利用し、アルゴリズムを 1 つ替えてもそのステージだけが再実行されます。
- **アトミックなプロジェクト保存**：一時ファイルに書き込んでから置き換えるため、保存中にクラッシュしても
  既存のプロジェクトは壊れません。BeatFrame プロジェクト以外のファイルへの上書き保存は拒否します。
- **バージョン付きのプロジェクト形式**（`beatframe.bundle/1`）：未知の新しいバージョンは明確な
  メッセージとともに拒否され、以前のビルドでフォルダー形式で保存したプロジェクトも開けます。
- **開くときに再プランニングしない**：保存したプロジェクトは、手動編集と元に戻す履歴も含めて保存時の
  まま復元されます。見つからないメディアは報告されますが開くことは妨げず、消去されたキャッシュ
  （プレビュー画像、デコード済み音声）は再構築されます。
- **検証付きのモデルダウンロード**：SHA-256 を確認し、まず `.part` ファイルとしてダウンロードします。
- **ユーザーの編集を保護**：ロックしたモーション、トランジション、カットは再プランニング後も残り、
  写真の追加・削除・並べ替えの際も対応する写真に付いていきます。
- **未保存の変更の追跡**：プロジェクトを最後に保存した状態と比較するため、保存時の状態まで元に戻すと
  「未保存」の印が消えます。

### パフォーマンス
- **GPU レンダリング**：OpenGL（moderngl）が 2× スーパーサンプリングでフレームを描画し、一時ファイルを
  使わずに ffmpeg へストリーミングします。
- **共通のシェーダー**（`shared/shaders/`）を WebGL2 プレビューと書き出しの両方で使うため、プレビューと
  MP4 が一致します（一致性テストあり）。
- **バックグラウンドの書き出しジョブ**は WebSocket で進捗を通知し、書き出し中もスタジオを使えます。
- **高速なタイムライン**：波形は事前計算したピークピラミッドから canvas に描画するため、長い曲でも
  ズームが滑らかです。
- **カットプランニング**：Numba でコンパイルされた動的計画法。
- **CUDA ライブラリの再利用**：onnxruntime-gpu は PyTorch に同梱の CUDA/cuDNN ライブラリを使うため、
  CUDA Toolkit を別途インストールする必要はありません。

### モジュール性とライセンス
- **プラグインレジストリ**：すべてのアルゴリズム／モデルは、順序付きフォールバックチェーンを持つ
  スロット内のプロバイダーです。UI または `--override` でその場で差し替えられます。
- **ライセンスゲート**：既定の `permissive` プロファイルでは、寛容なライセンス（MIT、Apache、BSD、
  ISC、LGPL）のプロバイダーのみを許可します。`personal` ではすべて許可します。ffmpeg の x264 は、
  ユーザー自身がインストールした別プログラムとして動作するため許可されています。BeatFrame の一部では
  なく、作成した動画のライセンスにも影響しません。
- **スキーマによる契約**：各ステージは Pydantic v2 ドキュメントのみをやり取りし、UI の型はそれに
  対応しています。

---

<a id="requirements-and-installation"></a>
## 動作環境とインストール

<a id="what-you-need"></a>
### 必要なもの
| 要件 | 備考 |
|---|---|
| Windows 10 または 11 | Linux/macOS は未検証です。 |
| [uv](https://docs.astral.sh/uv/) | Python パッケージマネージャー。Python 3.12 も自動でインストールします。`winget install astral-sh.uv` |
| [Node.js](https://nodejs.org/) 18 以上 | スタジオ UI のビルドに使用。`winget install OpenJS.NodeJS.LTS` |
| `PATH` 上の ffmpeg | 音声のデコードと MP4 のエンコード。`winget install Gyan.FFmpeg` の後、新しいターミナルを開いてください。 |
| OpenGL 3.3 対応のグラフィックスドライバー | Intel / AMD / NVIDIA のいずれの GPU でも可。描画に使用します。 |
| Microsoft Edge WebView2 | デスクトップウィンドウに使用。Windows 11 には標準で含まれます。 |
| NVIDIA GPU（任意） | AI モデルを GPU（CUDA）で実行します。比較的新しいドライバーであれば可。 |

### インストール
リポジトリのルートで実行します：
```powershell
# 1. Python エンジン
cd engine
uv sync --extra dev                                   # コアエンジン + テスト／チェックツール

# 2. AI オプションを 1 つ選択（推奨。なくても動作します）：
uv sync --extra dev --extra ai-cuda --extra ai-torch  # NVIDIA GPU：AI モデルを GPU で実行（約 3 GB）
uv sync --extra dev --extra ai-onnx --extra ai-torch  # NVIDIA GPU なし：同じ AI モデルを CPU で実行

# 3. スタジオ UI
cd ..\ui
npm install
npm run build                                         # デスクトップアプリは ui/dist を使用
```

AI モデルの重みは初回使用時に自動でダウンロードされます（[モデル](#models)を参照）。事前に取得する場合：
```powershell
cd engine
uv run beatframe models --download all
```

検出結果と利用可能なアルゴリズムを確認するには：
```powershell
uv run beatframe plugins
```

---

<a id="using-the-desktop-studio"></a>
## デスクトップスタジオの使い方
```powershell
cd engine
uv run app.py
```
1. 写真（ファイルまたはフォルダーごと）と曲を追加し、動画の形式を選んで **Make It** をクリックします。
   または **Try the demo project**（デモプロジェクトを試す）や、保存済みのプロジェクトを続けるには
   **Open project…** をクリックします。
2. プレビューを見ながらスタイル（テンポ／動き／トランジション／形式）を調整し、タイムライン上で
   カットをドラッグし、写真をダブルクリックして開始／終了のモーションを編集します。
3. いつでも **Save**（Ctrl+S）で `.beatframe` ファイルに保存できます。
4. **Export**：MP4 を書き出すか、DaVinci Resolve パッケージを書き出します。

UI の開発時は、`ui/` で `npm run dev`（Vite、ポート 5173）を実行し、エンジン API をポート 8000 で
動かします。[開発](#development)を参照してください。

---

<a id="command-line-usage-sample-commands"></a>
## コマンドラインの使い方（コマンド例）

すべてのコマンドは `engine/` で実行します：

```powershell
# プロジェクト + MP4 を作成（ハードウェアとプロファイルは自動検出）
uv run beatframe make D:\Photos\Trip D:\Music\song.mp3 --mp4 trip.mp4

# Reels/TikTok 向けの縦長動画、エネルギッシュなテンポ、パンチのあるトランジション
uv run beatframe make D:\Photos\Trip D:\Music\song.mp3 --aspect 9:16 `
  --pace energetic --transitions punchy --mp4 trip_vertical.mp4

# 30 fps の正方形動画、控えめな動き、別のバリエーション（シード）
uv run beatframe make D:\Photos\Trip D:\Music\song.mp3 --aspect 1:1 --fps 30 `
  --movement subtle --seed 7 --mp4 trip_square.mp4

# カスタム解像度
uv run beatframe make D:\Photos\Trip D:\Music\song.mp3 --width 2560 --height 1440 --mp4 trip_1440p.mp4

# DaVinci Resolve パッケージも書き出し、プロジェクト JSON を別の場所に保存
uv run beatframe make D:\Photos\Trip D:\Music\song.mp3 --resolve trip_resolve --project trip.json

# エンジンプロファイルを選択：auto（既定）| full_gpu | lite_cpu | fast_dev
uv run beatframe make D:\Photos\Trip D:\Music\song.mp3 --profile lite_cpu --mp4 trip.mp4

# --override slot.path=value で任意のアルゴリズムやモデルを差し替え
uv run beatframe make D:\Photos\Trip D:\Music\song.mp3 `
  --override planner.cut_planner.provider=greedy_beat_snap `
  --override output.nle_exporter.provider=fcpxml_a2_transform --resolve trip_resolve_a2

# CPU エンコードを強制、または低速・高画質の x264 を使用
uv run beatframe make D:\Photos\Trip D:\Music\song.mp3 `
  --override output.encoder.provider=ffmpeg_x264 --override output.encoder.crf=16 --mp4 trip_hq.mp4

# ローカルの視覚言語モデル（Ollama）で写真のキャプション／被写体を取得
#   （サーバーがキーを必要とする場合のみ BEATFRAME_VLM_API_KEY を設定）
uv run beatframe make D:\Photos\Trip D:\Music\song.mp3 `
  --override vision.vlm_grounder.provider=http_vlm `
  --override vision.vlm_grounder.base_url=http://127.0.0.1:11434/v1 `
  --override vision.vlm_grounder.model=qwen3-vl:4b --mp4 trip.mp4

# 同じ入力で 2 つの設定を A/B 比較（カット数、テンポ、処理時間）
uv run beatframe bench D:\Photos\Trip D:\Music\song.mp3 --a full_gpu --b lite_cpu
uv run beatframe bench D:\Photos\Trip D:\Music\song.mp3 `
  --override-b planner.cut_planner.provider=greedy_beat_snap

# 書き出した MP4 のカットが計画したビートに合っているか確認
uv run beatframe audit trip.mp4 project.json

# アルゴリズム、プロファイル、モデルを確認
uv run beatframe plugins
uv run beatframe profiles
uv run beatframe models
uv run beatframe models --download birefnet_lite

# プロジェクトの JSON Schema を書き出し（UI の TypeScript 型に使用）
uv run beatframe schema-export --out project.schema.json
```

`make` のオプション：`--project/-o`（プロジェクト JSON、既定は `project.json`）、`--mp4`、`--resolve`、
`--profile/-p`、`--override`（複数指定可）、`--pace`、`--movement`、`--transitions`、`--fps`
（既定 60）、`--aspect/-a`（16:9、9:16、1:1、4:5）、`--width` + `--height`、`--seed`。

---

<a id="dependencies"></a>
## 依存関係

### システムツール
ffmpeg、OpenGL 3.3 対応の GPU ドライバー、WebView2（[必要なもの](#what-you-need)を参照）。

### Python ライブラリ（`engine/pyproject.toml`、`uv sync` でインストール）
| 分野 | ライブラリ |
|---|---|
| コア／スキーマ | pydantic, pyyaml, numpy, scipy |
| 音声と音楽 | librosa, soundfile, pyloudnorm, numba |
| 画像とビジョン | opencv-python, pillow, pillow-heif, scikit-image, scenedetect |
| レンダリング | moderngl（OpenGL） |
| 書き出し | lxml（FCPXML） |
| アプリ／API／CLI | fastapi, uvicorn, httpx, pywebview, typer, rich |

オプションの extra（`ai-cuda` と `ai-onnx` はどちらか一方）：
| Extra | インストール内容 | 用途 |
|---|---|---|
| `ai-cuda` | onnxruntime-gpu（CUDA 12 ビルド） | NVIDIA GPU で BiRefNet を実行 |
| `ai-onnx` | onnxruntime（CPU） | CPU で BiRefNet を実行 |
| `ai-torch` | torch + torchaudio（Windows では CUDA 12.6 ビルド）、beat-this、einops、rotary-embedding-torch、soxr | Beat This! ビートトラッカー。NVIDIA GPU があれば使用 |
| `dev` | pytest, hypothesis, ruff, pyright | テストとコードチェック |

### UI ライブラリ（`ui/package.json`、`npm install` でインストール）
React 18、Mantine 7（コンポーネント）、zustand（状態管理）、Konva + react-konva（開始／終了フレーム
エディター）、twgl.js（WebGL2 プレビュー）、lucide-react（アイコン）、immer。Vite と TypeScript で
ビルドし、Vitest でテストします。

<a id="models"></a>
### モデル
初回使用時に `%LOCALAPPDATA%\BeatFrame\models` にダウンロードされます（`models/manifest.json` に記載）：
| モデル | 用途 | サイズ | ライセンス | 必要なもの |
|---|---|---|---|---|
| YuNet（`opencv_yunet`） | 顔検出 | 0.2 MB | MIT | 基本インストール |
| BiRefNet-lite ONNX（`birefnet_lite`） | 被写体／顕著性のセグメンテーション | 224 MB | MIT | `ai-cuda` または `ai-onnx`。`full_gpu` で使用 |
| Beat This! `final0` | ビート／ダウンビート検出 | 77 MB | MIT | `ai-torch`（torch hub のキャッシュに保存） |
| Beat This! `small0` | 小型のビートトラッカー | 8.5 MB | MIT | `ai-torch` |

これらのモデルがなくても、BeatFrame は内蔵アルゴリズム（librosa のビート検出、OpenCV Haar による
顔検出、スペクトル残差法による顕著性検出）にフォールバックするため、常にオフラインで動作します。

---

<a id="architecture"></a>
## アーキテクチャ

すべての AI モデルとプランニングアルゴリズムは、`beatframe.core.registry.StageRegistry` 内の型付き
スロットの背後にあります。スロット間のデータのやり取りは Pydantic v2 スキーマ（`MusicMap`、
`ImageAnalysis`、`FitReport`、`ProjectDocument`）のみで行います。各スロットは、ハードウェアと
ライセンスプロファイル（`permissive` / `personal`）で絞り込まれる順序付きフォールバックチェーンを
持ちます。

- **プロファイル**：`configs/profiles/full_gpu.yaml`、`lite_cpu.yaml`、`fast_dev.yaml`、および
  仮想プロファイル `auto`。
- **ステージキャッシュ**：SQLite + JSON。アセットのハッシュ、ステージ、プロバイダー、バージョン、
  設定をキーにします。アルゴリズムを替えるとそのステージだけが再実行されます。
- **共通の GLSL シェーダー**：`shared/shaders/` が WebGL2 プレビューと moderngl による書き出しの
  両方を駆動するため、プレビューと MP4 が一致します。

| グループ | スロット | プロバイダー（`full_gpu` の既定を先頭に記載） |
|---|---|---|
| `music` | `decoder` | `ffmpeg_canonical_wav` |
| `music` | `beat_tracker` | `beat_this`, `librosa_plp` |
| `music` | `section_segmenter` | `repetition_chorus`, `librosa_laplacian`, `fixed_phrase_grid` |
| `music` | `intensity_model` | `two_level_lra`, `rms_normalized` |
| `music` | `clarity_gate` | `peak_ibi_stability`, `always_beat` |
| `vision` | `face_detector` | `opencv_yunet`, `opencv_haar_fallback` |
| `vision` | `saliency_detector` | `birefnet_lite`, `opencv_spectral_residual` |
| `vision` | `object_detector` | `null`（プレースホルダー） |
| `vision` | `vlm_grounder` | `null`, `http_vlm` |
| `vision` | `quality_scorer` | `cv_quality_v1` |
| `planner` | `fit_advisor` | `integral_dstar`, `fixed_bpm_heuristic` |
| `planner` | `cut_planner` | `dp_beat_hierarchy`, `greedy_beat_snap`, `flow_mode_planner` |
| `planner` | `framing_planner` | `archetype_rule_v1`, `static_center` |
| `planner` | `transition_planner` | `loudness_adaptive`, `style_intensity_matrix`, `cuts_only` |
| `output` | `renderer` | `moderngl_glsl` |
| `output` | `encoder` | `ffmpeg_nvenc`, `ffmpeg_amf`, `ffmpeg_qsv`, `ffmpeg_x264` |
| `output` | `nle_exporter` | `fcpxml_a1_pan_rect`, `fcpxml_a2_transform`, `resolve_baked` |

リポジトリ構成：`engine/`（Python パッケージ `beatframe`、API サーバー、CLI、デスクトップシェル）、
`ui/`（React スタジオ）、`configs/profiles/`、`shared/shaders/`、`models/manifest.json`。

---

<a id="development"></a>
## 開発
```powershell
cd engine
uv run pytest                    # エンジンのテスト（ユニット + プロパティベース）
uv run ruff check . ; uv run ruff format .
uv run pyright

cd ..\ui
npm test                         # UI のテスト（Vitest）
npm run dev                      # Vite 開発サーバー、ポート 5173（/api を 127.0.0.1:8000 にプロキシ）
```
UI の変更は `npm run build` を実行するまでデスクトップアプリに反映されません。

---

<a id="license"></a>
## ライセンス

MIT。[LICENSE](LICENSE) を参照してください。オプションの AI モデルは実行時に各配布元からダウンロード
され、それぞれのライセンス（MIT）が適用されます。ffmpeg（GPL ライセンスの x264 エンコーダーを含む）は
ユーザーが別途インストールし、独立したプログラムとして動作するもので、本プロジェクトとともに配布される
ものではありません。
