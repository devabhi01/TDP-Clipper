# 🎬 TDP Clipper

An automated video engine that converts full-length YouTube videos, podcasts, and livestreams into high-quality, viral **9:16 YouTube Shorts / TikTok / Reels**.

---

## ⚡ Core Features

1. **High Quality YouTube Downloader**
   - Automatically downloads YouTube videos in highest available resolution (4K, 1440p, 1080p 60fps) and best audio via `yt-dlp`.
2. **AI Viral Moment Detection (Google Gemini AI + Audio Heuristics)**
   - **Google Gemini AI Integration**: Analyzes the complete video transcript to pinpoint peak retention moments, emotional hooks, punchlines, and storytelling climaxes.
   - **Viral Metadata Auto-Generation**: Automatically drafts:
     - 🏷️ **Click-Worthy Viral Titles** with high-CTR emojis.
     - 📝 **Engaging Video Descriptions** with hooks and call-to-actions.
     - 🏷️ **Trending Hashtags** (`#Shorts`, `#TDPClipper`, `#Viral`, etc.).
     - 🖼️ **Eye-Catching Thumbnails** with bold headline text extracted from peak moments.
   - **Offline Fallback**: If no Gemini API key is provided, the engine seamlessly uses local RMS audio volume dynamics + Whisper word timestamps.
3. **Smart 9:16 Shorts Framing**
   - **🤖 Auto-Detect Facecam (Top) + Gameplay (Bottom) (Default)**:
     - Automatically scans video frames to detect where the streamer's facecam/webcam is located (top-left, top-right, bottom corners, etc.).
     - Crops and scales the facecam for the top half (1080x960) and gameplay for the bottom half (1080x960) with a sleek divider line.
     - *If no webcam is detected, it automatically falls back to blurred backdrop mode!*
   - **🎙️ Podcast Split (`podcast_split`)**: Scene-aware 1, 2, or 3 speaker framing that adapts automatically on camera cuts (multi-speaker split vs. full-screen 9:16 single-speaker close-up vs. blurred B-roll).
   - **🎬 Blurred Backdrop Mode (`blur_background`)**: The full 16:9 widescreen frame is centered with no content cut off, surrounded by a high-res blurred matching background.
   - **✂️ Smart Center Crop (`crop_center`)**: Direct 9:16 crop for talking-head content.
4. **Dynamic Animated Subtitles (Shorts Style)**
   - Generates animated `.ass` subtitles with electric yellow/white word-by-word highlights in the style of Alex Hormozi and MrBeast.
5. **High Quality Export**
   - Visual lossless 1080x1920 60fps export via FFmpeg (`libx264`, `crf 18`, `preset medium`, `320k AAC` audio).
6. **Web UI, CLI & One-Click Windows Packaging**
   - Clean dark-theme Creator Web Dashboard (with **⚙️ API Config** modal for saving your Gemini API key), CLI, Docker dev/prod setups, and a standalone Windows `.exe` launcher.

---

## 🚀 Quick Start

### Option 1: Windows Standalone `.exe` (Non-Tech Users)
1. Download `TDPClipper.exe` from GitHub Releases.
2. Double-click `TDPClipper.exe` — on first launch it downloads `TDPClipper-win64.zip` from GitHub Releases into `runtime/`, starts the server, and opens `http://localhost:8000`.

### Option 2: One-Click Windows Launcher (`tdpclipper.bat`)
Double-click `tdpclipper.bat`:
- If **Docker Desktop** is running, it builds and starts `docker-compose.prod.yml` (`tdpclipper` container with NVIDIA GPU).
- If **Docker** is not installed/running, it automatically sets up `.venv`, installs `requirements.txt` (requires Python 3.11+ & FFmpeg), and runs `python run.py`.

### Option 3: Docker (Development & Production)
- **Development (live `./app` mount):**
  ```bash
  docker compose up --build -d
  ```
- **Production (self-contained image + healthcheck):**
  ```bash
  docker compose -f docker-compose.prod.yml up --build -d
  ```

### Option 4: Direct Python
```bash
python run.py
```

### Build Windows `.exe` & Release Zip
```bat
build_exe.bat
```
Generates `dist\TDPClipper.exe` (tiny bootstrapper to share with users) and `dist\TDPClipper-win64.zip` (upload to GitHub Releases).

### Open the Web Dashboard
Open your browser and navigate to:
```
http://localhost:8000
```
- Paste your YouTube video link.
- Optionally click **⚙️ API Config** in the top-right header to save your Google Gemini API key.
- Select how many viral shorts to extract (1, 3, or 5) and pick your framing mode.
- Click **"Extract Viral Shorts"** to watch live progress and preview/download your rendered videos.

---

## 💻 Running via CLI (Headless / Scripts)

You can also run jobs directly from your command line:

```bash
docker compose run --rm video-engine python cli.py --url "https://www.youtube.com/watch?v=YOUR_VIDEO_ID" --shorts 3
```

### CLI Arguments:
- `--url`: YouTube link (required)
- `--shorts`: Number of viral clips to extract (default: `3`)
- `--mode`: Framing mode (`auto_split_facecam`, `podcast_split`, `blur_background`, `crop_center`, etc.)
- `--no-captions`: Skip burning subtitles
- `--whisper-model`: Whisper size (`tiny`, `base`, `small`, `medium`)

---

## 📁 Storage Folders

All generated files remain on your host computer:
- `downloads/`: Raw downloaded YouTube videos and audio tracks.
- `outputs/`: Finished 1080x1920 YouTube Shorts ready to publish.

---

## ⚙️ Configuration (.env)

Customize parameters in `.env`:
```env
WHISPER_MODEL=base
```
