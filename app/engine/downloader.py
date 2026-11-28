import os
import re
import time
import threading
import subprocess
import logging
from collections import deque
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
                "is_live": bool(info.get("is_live", False)),
                "was_live": bool(info.get("was_live", False)),
            }

    def _probe_duration(self, file_path: str, fallback: float = 0.0) -> float:
        """Probe exact media duration in seconds using ffprobe."""
        try:
            res = subprocess.run(
                [
                    "ffprobe", "-v", "error",
                    "-show_entries", "format=duration",
                    "-of", "default=noprint_wrappers=1:nokey=1",
                    file_path
                ],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                timeout=10
            )
            val = res.stdout.strip()
            if val:
                return float(val)
        except Exception:
            pass
        return fallback

    def _download_live_segment(
        self,
        url: str,
        info_dict: Dict[str, Any],
        quality: str,
        live_capture_seconds: int = 300,
        progress_callback: Optional[Callable[[float, str], None]] = None,
        cancel_check: Optional[Callable[[], bool]] = None,
        register_process: Optional[Callable[[Any], None]] = None,
        unregister_process: Optional[Callable[[Any], None]] = None,
        chunk_idx: Optional[int] = None
    ) -> Dict[str, Any]:
        """
        Capture a bounded live-stream window from an active YouTube Live broadcast
        using yt-dlp stream URLs + FFmpeg so the pipeline never hangs indefinitely.
        """
        video_id = info_dict["id"]
        safe_title = sanitize_filename(info_dict["title"])
        capture_sec = max(30, min(1800, int(live_capture_seconds or 300)))
        chunk_tag = f"c{chunk_idx:03d}_" if chunk_idx is not None else ""
        out_path = os.path.join(self.download_dir, f"{video_id}_live_{chunk_tag}{int(time.time())}_{safe_title[:20]}.mp4")

        # Prefer single muxed HLS live stream to avoid dual-playlist deadlocks
        live_quality_map = {
            "best": "b/bv*+ba/best",
            "4k": "b[height<=2160]/bv*[height<=2160]+ba/b/best",
            "1080p": "b[height<=1080]/bv*[height<=1080]+ba/b[height<=1080]/b/best",
            "720p": "b[height<=720]/bv*[height<=720]+ba/b[height<=720]/b/best",
        }
        format_str = live_quality_map.get(str(quality).lower(), live_quality_map["1080p"])

        if progress_callback:
            progress_callback(2.0, f"Detected LIVE stream! Resolving {quality} stream URL...")

        with yt_dlp.YoutubeDL({"format": format_str, "quiet": True, "no_warnings": True}) as ydl:
            stream_info = ydl.extract_info(url, download=False)

        req_formats = stream_info.get("requested_formats")
        cmd = ["ffmpeg", "-y", "-rw_timeout", "15000000"]
        if req_formats and len(req_formats) >= 2:
            v_url = req_formats[0].get("url")
            a_url = req_formats[1].get("url")
            cmd.extend(["-i", v_url, "-i", a_url, "-t", str(capture_sec), "-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy", "-c:a", "aac", "-b:a", "192k"])
        else:
            direct_url = stream_info.get("url")
            if not direct_url:
                raise RuntimeError("Could not resolve live stream URL from YouTube.")
            cmd.extend(["-i", direct_url, "-t", str(capture_sec), "-c", "copy"])

        # Fragmented MP4 ensures recorded footage stays playable even if stopped early
        cmd.extend(["-movflags", "frag_keyframe+empty_moov", out_path])
        logger.info(f"Capturing LIVE stream for {capture_sec}s into {out_path}")

        lbl = f"Chunk #{chunk_idx}" if chunk_idx is not None else "LIVE stream"
        self._run_ffmpeg_capture(
            cmd=cmd,
            out_path=out_path,
            expected_sec=capture_sec,
            timeout_sec=capture_sec + 90,
            label=f"Capturing {lbl} ({quality})",
            progress_callback=progress_callback,
            cancel_check=cancel_check,
            register_process=register_process,
            unregister_process=unregister_process
        )

        actual_dur = self._probe_duration(out_path, fallback=float(capture_sec))
        if progress_callback:
            progress_callback(100.0, f"Live capture complete ({actual_dur:.1f}s recorded)!")

        return {
            "file_path": os.path.abspath(out_path),
            "video_id": video_id,
            "title": info_dict["title"],
            "duration": actual_dur,
            "thumbnail": info_dict["thumbnail"],
            "uploader": info_dict["uploader"],
            "is_live": True,
        }

    def _run_ffmpeg_capture(
        self,
        cmd: list,
        out_path: str,
        expected_sec: int,
        timeout_sec: int,
        label: str,
        progress_callback: Optional[Callable[[float, str], None]] = None,
        cancel_check: Optional[Callable[[], bool]] = None,
        register_process: Optional[Callable[[Any], None]] = None,
        unregister_process: Optional[Callable[[Any], None]] = None
    ):
        """Run an FFmpeg capture/range-download command with non-blocking stderr drain & cancel support."""
        proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, universal_newlines=True, errors="replace")
        stderr_tail = deque(maxlen=40)

        def _drain_stderr():
            try:
                for line in proc.stderr:
                    stderr_tail.append(line.rstrip())
            except Exception:
                pass

        drain_thread = threading.Thread(target=_drain_stderr, daemon=True)
        drain_thread.start()

        if register_process:
            register_process(proc)

        start_ts = time.time()
        last_report = -1.0
        try:
            while proc.poll() is None:
                if cancel_check and cancel_check():
                    proc.kill()
                    raise InterruptedError("Stream capture stopped by user.")
                elapsed = time.time() - start_ts
                pct = min(98.0, (elapsed / float(max(1, expected_sec))) * 100.0)
                if progress_callback and (elapsed - last_report >= 1.5):
                    last_report = elapsed
                    progress_callback(pct, f"{label}: {int(elapsed)}s elapsed...")
                if elapsed > timeout_sec:
                    proc.terminate()
                    try:
                        proc.wait(timeout=4)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                    break
                time.sleep(0.25)

            proc.wait()
            drain_thread.join(timeout=2)
            if proc.returncode != 0 and not (os.path.exists(out_path) and os.path.getsize(out_path) > 512 * 1024):
                err_txt = "\n".join(stderr_tail)
                raise RuntimeError(f"FFmpeg capture failed: {err_txt[-400:] if err_txt else 'unknown error'}")
        finally:
            if unregister_process:
                unregister_process(proc)

    def download_vod_chunk(
        self,
        url: str,
        info_dict: Dict[str, Any],
        start_sec: float,
        chunk_seconds: int = 300,
        quality: str = "1080p",
        chunk_idx: int = 1,
        progress_callback: Optional[Callable[[float, str], None]] = None,
        cancel_check: Optional[Callable[[], bool]] = None,
        register_process: Optional[Callable[[Any], None]] = None,
        unregister_process: Optional[Callable[[Any], None]] = None
    ) -> Dict[str, Any]:
        """
        Download only a [start_sec, start_sec + chunk_seconds] slice of a long YouTube VOD
        using yt-dlp's native download_ranges so multi-hour videos download at full speed without stalling.
        """
        if cancel_check and cancel_check():
            raise InterruptedError("Download stopped by user.")

        video_id = info_dict["id"]
        safe_title = sanitize_filename(info_dict["title"])
        dur_sec = max(20, int(chunk_seconds))
        end_sec = float(start_sec) + float(dur_sec)
        base_tmpl = os.path.join(self.download_dir, f"{video_id}_vod_c{chunk_idx:03d}_{int(start_sec)}s_{safe_title[:18]}.%(ext)s")

        quality_map = {
            "best": "bv*[ext=mp4]+ba[ext=m4a]/b[ext=mp4]/bestvideo+bestaudio/best",
            "4k": "bv*[height<=2160][ext=mp4]+ba[ext=m4a]/bv*[height<=2160]+ba/b[ext=mp4]/best",
            "1080p": "bv*[height<=1080][ext=mp4]+ba[ext=m4a]/bv*[height<=1080]+ba/b[height<=1080][ext=mp4]/best",
            "720p": "bv*[height<=720][ext=mp4]+ba[ext=m4a]/bv*[height<=720]+ba/b[height<=720][ext=mp4]/best",
        }
        format_str = quality_map.get(str(quality).lower(), quality_map["1080p"])

        def _hook(d):
            if cancel_check and cancel_check():
                raise InterruptedError("VOD chunk download stopped by user.")
            if d.get("status") == "downloading" and progress_callback:
                total_bytes = d.get("total_bytes") or d.get("total_bytes_estimate") or 1
                downloaded = d.get("downloaded_bytes", 0)
                pct = min(99.0, (downloaded / total_bytes) * 100.0)
                progress_callback(pct, f"Downloading VOD Chunk #{chunk_idx} ({quality}): {pct:.0f}%")

        ydl_opts = {
            "format": format_str,
            "outtmpl": base_tmpl,
            "merge_output_format": "mp4",
            "download_ranges": yt_dlp.utils.download_range_func(None, [(float(start_sec), end_sec)]),
            "force_keyframes_at_cuts": True,
            "progress_hooks": [_hook],
            "quiet": True,
            "no_warnings": True,
        }

        logger.info(f"Downloading VOD Chunk #{chunk_idx} ({start_sec:.0f}s -> {end_sec:.0f}s) via yt-dlp download_ranges...")
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            res = ydl.extract_info(url, download=True)
            filename = ydl.prepare_filename(res)
            base, _ = os.path.splitext(filename)
            out_path = f"{base}.mp4"
            if not os.path.exists(out_path) and os.path.exists(filename):
                out_path = filename

        if not os.path.exists(out_path) or os.path.getsize(out_path) < 256 * 1024:
            raise RuntimeError(f"VOD Chunk #{chunk_idx} download produced empty file.")

        actual_dur = self._probe_duration(out_path, fallback=float(dur_sec))
        return {
            "file_path": os.path.abspath(out_path),
            "video_id": video_id,
            "title": info_dict["title"],
            "duration": actual_dur,
            "start_offset": float(start_sec),
            "thumbnail": info_dict["thumbnail"],
            "uploader": info_dict["uploader"],
            "is_live": False,
        }

    def capture_live_chunk(
        self,
        url: str,
        info_dict: Dict[str, Any],
        quality: str = "1080p",
        chunk_seconds: int = 300,
        chunk_idx: int = 1,
        progress_callback: Optional[Callable[[float, str], None]] = None,
        cancel_check: Optional[Callable[[], bool]] = None,
        register_process: Optional[Callable[[Any], None]] = None,
        unregister_process: Optional[Callable[[Any], None]] = None
    ) -> Dict[str, Any]:
        """Public helper to capture a single numbered chunk from an active live stream."""
        return self._download_live_segment(
            url=url,
            info_dict=info_dict,
            quality=quality,
            live_capture_seconds=chunk_seconds,
            progress_callback=progress_callback,
            cancel_check=cancel_check,
            register_process=register_process,
            unregister_process=unregister_process,
            chunk_idx=chunk_idx
        )

    def capture_preview_snapshot(
        self,
        url: str,
        output_jpg: str,
        timestamp_sec: float = 15.0
    ) -> Dict[str, Any]:
        """
        Grab a single high-resolution JPEG frame from a YouTube video or active LIVE stream
        without downloading the whole video, for interactive facecam selection.
        """
        os.makedirs(os.path.dirname(os.path.abspath(output_jpg)), exist_ok=True)
        ydl_opts = {
            "format": "b[height<=1080]/bv*[height<=1080]/b/best",
            "quiet": True,
            "no_warnings": True,
        }
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=False)

        is_live = bool(info.get("is_live", False))
        duration = float(info.get("duration") or 0.0)
        stream_url = info.get("url")
        if not stream_url and info.get("requested_formats"):
            stream_url = info["requested_formats"][0].get("url")
        if not stream_url:
            raise RuntimeError("Could not resolve video stream URL for snapshot.")

        cmd = ["ffmpeg", "-y", "-rw_timeout", "15000000"]
        if not is_live:
            seek_t = max(1.0, float(timestamp_sec))
            if duration > 2.0:
                seek_t = min(seek_t, max(1.0, duration - 2.0))
            cmd.extend(["-ss", str(seek_t)])

        cmd.extend(["-i", stream_url, "-frames:v", "1", "-q:v", "2", output_jpg])
        res = subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, timeout=30)
        if res.returncode != 0 or not os.path.exists(output_jpg):
            err = res.stderr.decode("utf-8", errors="ignore")[-300:]
            raise RuntimeError(f"Snapshot capture failed: {err}")

        import cv2
        img = cv2.imread(output_jpg)
        h, w = img.shape[:2] if img is not None else (720, 1280)
        return {
            "file_path": os.path.abspath(output_jpg),
            "width": int(w),
            "height": int(h),
            "is_live": is_live,
            "duration": duration,
            "title": info.get("title", "Video"),
        }

    def download(
        self,
        url: str,
        quality: str = "1080p",
        progress_callback: Optional[Callable[[float, str], None]] = None,
        cancel_check: Optional[Callable[[], bool]] = None,
        live_capture_seconds: int = 180,
        register_process: Optional[Callable[[Any], None]] = None,
        unregister_process: Optional[Callable[[Any], None]] = None
    ) -> Dict[str, Any]:
        """
        Download YouTube video or capture a bounded window of an active LIVE stream.
        If VOD file already exists locally in download_dir, skip download.
        """
        if cancel_check and cancel_check():
            raise InterruptedError("Download stopped by user.")

        info_dict = self.extract_info(url)
        video_id = info_dict["id"]

        if cancel_check and cancel_check():
            raise InterruptedError("Download stopped by user.")

        if info_dict.get("is_live"):
            return self._download_live_segment(
                url=url,
                info_dict=info_dict,
                quality=quality,
                live_capture_seconds=live_capture_seconds,
                progress_callback=progress_callback,
                cancel_check=cancel_check,
                register_process=register_process,
                unregister_process=unregister_process
            )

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
