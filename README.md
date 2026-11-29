# 🎬 TDP Clipper

Turn any YouTube video, podcast, or livestream into ready-to-post **9:16 YouTube Shorts, TikToks, and Instagram Reels** with automatic framing, animated word-by-word captions, and AI-generated titles & thumbnails.

---

## ✨ What It Does

- **One-Click Vertical Framing:**
  - **Gaming / Reaction (`auto_split_facecam`):** Automatically finds your facecam and stacks it above gameplay.
  - **Podcast (`podcast_split`):** Automatically splits 2–3 speakers and switches to full-screen on single-speaker close-ups.
  - **Blurred Backdrop / Center Crop:** Clean 9:16 framing for any other video style.
- **Animated Captions:** Word-by-word highlighted subtitles burned directly into the video.
- **AI Viral Detection (Optional):** Paste a free Google Gemini API key in **⚙️ API Config** for smarter clip selection, titles, descriptions, hashtags, and thumbnails — or leave it blank to run 100% offline.

---

## 🚀 How to Install & Run (Windows)

### Option 1: Standalone `.exe` (Easiest — No Setup Needed)
1. Download **`TDPClipper.exe`** from the [**Latest Release**](https://github.com/devabhi01/TDP-Clipper/releases/latest) ([Direct Download](https://github.com/devabhi01/TDP-Clipper/releases/latest/download/TDPClipper.exe)).
2. Put it in a folder (for example, `Desktop\TDP Clipper\TDPClipper.exe`) and double-click it.
3. On the first launch, it automatically downloads the runtime files into a `runtime/` folder and opens **`http://localhost:8000`** in your browser.
4. Keep the small console window open while clipping; close it when you're done.

### Option 2: Using `tdpclipper.bat` (From Source Zip / Git)
1. Download or clone this repository.
2. Double-click **`tdpclipper.bat`**:
   - If **Docker Desktop** is running, it starts the GPU container automatically.
   - Otherwise, it sets up Python automatically (requires Python 3.11+ and FFmpeg) and opens **`http://localhost:8000`**.

---

## 🎯 How to Make Clips

1. Open **`http://localhost:8000`** in your browser.
2. *(Optional)* Click **⚙️ API Config** in the top-right corner to save your Google Gemini API key.
3. Paste a YouTube video, podcast, or livestream URL.
4. Choose your **Framing Mode** and number of clips.
5. Click **⚡ Extract Viral Shorts**.
6. Preview and download your finished `1080x1920` Shorts directly from the dashboard (also saved in the `outputs/` folder next to `TDPClipper.exe`).
