# 🎬 Viral Shorts Video Engine (GTA VI & Creator Studio)

An automated video engine running in **Docker** that converts full-length YouTube videos into high-quality, viral **9:16 YouTube Shorts / TikTok / Reels**.

---

## ⚡ Core Features

1. **High Quality YouTube Downloader**
   - Automatically downloads YouTube videos in highest available resolution (4K, 1440p, 1080p 60fps) and best audio via `yt-dlp`.
2. **AI Viral Moment Detection (Google Gemini AI + Audio Heuristics)**
   - **Google Gemini AI Integration**: Analyzes the complete video transcript to pinpoint peak retention moments, emotional hooks, punchlines, and storytelling climaxes.
   - **Viral Metadata Auto-Generation**: Automatically drafts:
     - 🏷️ **Click-Worthy Viral Titles** with high-CTR emojis.
     - 📝 **Engaging Video Descriptions** with hooks and call-to-actions.
     - 🏷️ **Trending Hashtags** (`#Shorts`, `#GTA6`, `#Gaming`, etc.).
     - 🖼️ **Eye-Catching Thumbnails** with bold yellow/black headline text extracted from peak moments.
   - **Offline Fallback**: If no Gemini API key is provided, the engine seamlessly uses local RMS audio volume dynamics + Whisper word timestamps.
3. **Smart 9:16 Shorts Framing**
   - **🤖 Auto-Detect Facecam (Top) + Gameplay (Bottom) (Default)**:
     - Automatically scans video frames to detect where the streamer's facecam/webcam is located (top-left, top-right, bottom corners, etc.).
     - Crops and scales the facecam for the top half (1080x960).
     - Crops and scales widescreen gameplay for the bottom half (1080x960).
     - Adds a sleek creator divider line separating facecam and gameplay.
     - *If no webcam is detected, it automatically falls back to blurred backdrop mode!*
   - **🎬 Blurred Backdrop Mode (`blur_background`)**: The full 16:9 widescreen frame is centered with no content cut off, surrounded by a high-res blurred matching background.
   - **✂️ Smart Center Crop (`crop_center`)**: Direct 9:16 crop for talking-head content.
4. **Dynamic Animated Subtitles (Shorts Style)**
   - Generates animated `.ass` subtitles with electric yellow/white word-by-word highlights in the style of Alex Hormozi and MrBeast.
5. **High Quality Export**
   - Visual lossless 1080x1920 60fps export via FFmpeg (`libx264`, `crf 18`, `preset medium`, `320k AAC` audio).
6. **Dockerized with Web UI & CLI**
   - Clean dark-theme Creator Web Dashboard + Command-line interface.

---

## 🚀 Quick Start (Docker)

### 1. Build and Start the Docker Container
```bash
docker compose up --build -d
```

### 2. Open the Web Dashboard
Open your browser and navigate to:
```
http://localhost:8000
```
- Paste your YouTube video link.
- Select how many viral shorts to extract (1, 3, or 5).
- Pick your framing mode (`blur_background` or `crop_center`).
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
- `--mode`: Framing mode (`blur_background` or `crop_center`)
- `--no-captions`: Skip burning subtitles
- `--whisper-model`: Whisper size (`tiny`, `base`, `small`, `medium`)

---

## 📁 Storage Folders

The container mounts local directories so all files remain on your host computer:
- `downloads/`: Raw downloaded YouTube videos and audio tracks.
- `outputs/`: Finished 1080x1920 YouTube Shorts ready to publish.

---

## ⚙️ Configuration (.env)

Customize parameters in `.env`:
```env
WHISPER_MODEL=base
```
