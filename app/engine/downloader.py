import os
import re
import logging
from typing import Dict, Any, Callable, Optional
import yt_dlp

logger = logging.getLogger("video_engine.downloader")

def sanitize_filename(name: str) -> str:
    """Sanitize title for safe filesystem storage."""
    clean = re.sub(r'[\\/*?:"<>|]', "", name)
    return clean[:80].strip() or "video"

class YouTubeDownloader:
    def __init__(self, download_dir: str = "downloads"):
        self.download_dir = download_dir
        os.makedirs(self.download_dir, exist_ok=True)

    def extract_info(self, url: str) -> Dict[str, Any]:
        """Fetch video metadata without downloading."""
        ydl_opts = {
            "quiet": True,
            "no_warnings": True,
            "skip_download": True,
        }
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=False)
            return {
                "id": info.get("id"),
                "title": info.get("title", "Untitled"),
                "duration": info.get("duration", 0),
                "uploader": info.get("uploader", "Unknown"),
                "thumbnail": info.get("thumbnail"),
                "view_count": info.get("view_count", 0),
                "fps": info.get("fps", 30),
                "width": info.get("width"),
                "height": info.get("height"),
            }

    def download(
        self,
        url: str,
        quality: str = "1080p",
        progress_callback: Optional[Callable[[float, str], None]] = None,
        cancel_check: Optional[Callable[[], bool]] = None
    ) -> Dict[str, Any]:
        """
        Download YouTube video in specified quality (1080p, 720p, 4k, best).
        If video file already exists locally in download_dir, skip download.
        """
        if cancel_check and cancel_check():
            raise InterruptedError("Download stopped by user.")

        info_dict = self.extract_info(url)
        video_id = info_dict["id"]

        if cancel_check and cancel_check():
            raise InterruptedError("Download stopped by user.")

        # Check if video already exists in download directory (exclude partial/temp streams)
        for f in os.listdir(self.download_dir):
            if (
                f.startswith(f"{video_id}_") 
                and f.endswith(".mp4") 
                and not f.endswith(".temp.mp4")
                and not f.endswith(".part")
                and not any(f.endswith(f".f{num}.mp4") for num in range(1, 1000))
            ):
                full_existing = os.path.join(self.download_dir, f)
                if os.path.exists(full_existing) and os.path.getsize(full_existing) > 1024 * 1024:
                    logger.info(f"Video {video_id} already exists locally: {f}. Skipping download!")
                    if progress_callback:
                        progress_callback(100.0, f"Using existing downloaded video: {f}")
                    return {
                        "file_path": os.path.abspath(full_existing),
                        "video_id": video_id,
                        "title": info_dict["title"],
                        "duration": info_dict["duration"],
                        "thumbnail": info_dict["thumbnail"],
                        "uploader": info_dict["uploader"],
                    }

        safe_title = sanitize_filename(info_dict["title"])
        output_template = os.path.join(self.download_dir, f"{video_id}_%(title)s.%(ext)s")

        # Map quality option to yt-dlp format string
        quality_map = {
            "best": "bv*[ext=mp4]+ba[ext=m4a]/b[ext=mp4]/bestvideo+bestaudio/best",
            "4k": "bv*[height<=2160][ext=mp4]+ba[ext=m4a]/bv*[height<=2160]+ba/b[ext=mp4]/best",
            "1080p": "bv*[height<=1080][ext=mp4]+ba[ext=m4a]/bv*[height<=1080]+ba/b[height<=1080][ext=mp4]/best",
            "720p": "bv*[height<=720][ext=mp4]+ba[ext=m4a]/bv*[height<=720]+ba/b[height<=720][ext=mp4]/best",
        }
        format_str = quality_map.get(str(quality).lower(), quality_map["1080p"])

        def hook(d):
            if cancel_check and cancel_check():
                raise InterruptedError("Download stopped by user.")
            if d.get("status") == "downloading" and progress_callback:
                total_bytes = d.get("total_bytes") or d.get("total_bytes_estimate") or 1
                downloaded = d.get("downloaded_bytes", 0)
                pct = min(99.0, (downloaded / total_bytes) * 100.0)
                speed = d.get("_speed_str", "N/A")
                eta = d.get("_eta_str", "N/A")
                progress_callback(pct, f"Downloading ({quality}): {pct:.1f}% (Speed: {speed}, ETA: {eta})")
            elif d.get("status") == "finished" and progress_callback:
                progress_callback(100.0, "Download complete. Merging streams...")

        ydl_opts = {
            "format": format_str,
            "outtmpl": output_template,
            "merge_output_format": "mp4",
            "progress_hooks": [hook],
            "quiet": True,
            "no_warnings": True,
            "postprocessors": [
                {
                    "key": "FFmpegVideoRemuxer",
                    "preferedformat": "mp4",
                }
            ],
        }

        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            res = ydl.extract_info(url, download=True)
            filename = ydl.prepare_filename(res)
            # Ensure filename ends with mp4
            base, _ = os.path.splitext(filename)
            final_mp4 = f"{base}.mp4"
            if not os.path.exists(final_mp4) and os.path.exists(filename):
                final_mp4 = filename

        return {
            "file_path": os.path.abspath(final_mp4),
            "video_id": video_id,
            "title": info_dict["title"],
            "duration": info_dict["duration"],
            "thumbnail": info_dict["thumbnail"],
            "uploader": info_dict["uploader"],
        }
