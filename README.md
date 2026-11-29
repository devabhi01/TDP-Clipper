# 🛠️ TDP Clipper — Developer Guide (`dev` branch)

> Looking to just install and run TDP Clipper? See the **`main`** branch `README.md` for the non-technical user guide.

An automated 9:16 video clipping engine built with **FastAPI**, **OpenCV**, **faster-whisper**, **FFmpeg**, and optional **Google Gemini AI**.

---

## 🧱 Architecture Overview

- `app/main.py` — FastAPI server, SSE/status endpoints, `JobController` cancellation, `/health`.
- `app/engine/pipeline.py` — End-to-end clipping pipeline (download, audio extraction, transcription, viral moment selection, framing, rendering, thumbnails).
- `app/engine/face_detector.py` — Corner webcam detection (`detect_facecam`) & scene-aware podcast speaker detection (`detect_podcast_segments`).
- `app/engine/video_processor.py` — FFmpeg `filter_complex` 9:16 rendering (`auto_split_facecam`, `podcast_split`, `blur_background`, `crop_center`).
- `app/engine/subtitle_gen.py` — Word-by-word animated `.ass` subtitle generator.
- `app/engine/gemini_ai.py` / `viral_finder.py` — Gemini AI viral scoring + offline RMS/keyword fallback.
- `run.py` — Production Uvicorn entrypoint (`workers=1`, `.env` loader, Windows CUDA/FFmpeg path registration).
- `launcher.py` — Tiny stdlib Windows bootstrapper (`TDPClipper.exe`) that downloads `TDPClipper-win64.zip` from GitHub Releases on first run.

---

## 💻 Local Development Setup

### Option A: Docker (Live Mount)
`docker-compose.yml` mounts `./app:/app/app` into `tdpclipper`:
```bash
docker compose up -d
```
- HTML/JS/CSS edits reflect immediately.
- Python edits require:
  ```bash
  docker restart tdpclipper
  ```
- Syntax check inside container:
  ```bash
  docker exec tdpclipper python -m py_compile /app/app/main.py
  ```

### Option B: Native Python
Requires Python 3.11+ and FFmpeg on `PATH`:
```bash
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python run.py
```

---

## 🚀 Production & Release Packaging

### Production Docker (`docker-compose.prod.yml`)
Self-contained image (no `./app` mount), `/health` check, `restart: unless-stopped`, NVIDIA GPU reservation:
```bash
docker compose -f docker-compose.prod.yml up -d --build
```

### Build Windows `.exe` & GitHub Release Bundle
```bat
build_exe.bat
```
Produces:
1. `dist\TDPClipper.exe` (~9 MB) — Tiny bootstrapper to share with end users.
2. `dist\TDPClipper-win64.zip` — Full `--onedir` runtime (with FFmpeg + NVIDIA CUDA/cuDNN libs). Upload both files to [GitHub Releases](https://github.com/devabhi01/TDP-Clipper/releases) (the launcher downloads `TDPClipper-win64.zip` from `releases/latest/download/TDPClipper-win64.zip`).

---

## 💻 CLI Usage
```bash
docker exec tdpclipper python cli.py --url "https://www.youtube.com/watch?v=VIDEO_ID" --shorts 3 --mode podcast_split
```
- `--mode`: `auto_split_facecam`, `podcast_split`, `blur_background`, `crop_center`, `facecam_top_left`, `facecam_top_right`, `facecam_bottom_left`, `facecam_bottom_right`
- `--whisper-model`: `tiny`, `base`, `small`, `medium`
- `--no-captions`: Export without burned-in `.ass` subtitles

---

## 🔀 Branch Workflow (`dev` → `main`)
- All development and testing happen on **`dev`**.
- **`main`** keeps the user-facing `README.md` and production-tested code.
- When merging `dev` into `main`, preserve `main`'s user `README.md` (e.g. `git checkout main && git merge dev --no-commit && git checkout HEAD -- README.md && git commit`).
