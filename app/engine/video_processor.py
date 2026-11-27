import os
import time
import subprocess
import logging
from typing import Optional, Callable, Any
from .face_detector import FacecamDetector

logger = logging.getLogger("video_engine.video_processor")

class VideoProcessor:
    def __init__(self, output_dir: str = "outputs"):
        self.output_dir = output_dir
        os.makedirs(self.output_dir, exist_ok=True)
        self.face_detector = FacecamDetector()

    def export_short(
        self,
        video_path: str,
        start_time: float,
        end_time: float,
        output_filename: str,
        mode: str = "auto_split_facecam",
        ass_subtitles_path: Optional[str] = None,
        progress_callback: Optional[Callable[[float, str], None]] = None,
        series_part: Optional[int] = None,
        series_title: Optional[str] = None,
        cancel_check: Optional[Callable[[], bool]] = None,
        register_process: Optional[Callable[[Any], None]] = None,
        unregister_process: Optional[Callable[[Any], None]] = None
    ) -> str:
        """
        Export a high-quality 9:16 YouTube Short (1080x1920).
        Framing Modes:
            - auto_split_facecam: (DEFAULT) Automatically detects where the creator's facecam/webcam is,
                                  crops it for the top half (1080x960), and puts center gameplay on bottom (1080x960).
            - blur_background: Blurred backdrop + sharp centered 16:9 content
            - crop_center: Direct 9:16 center crop
        """
        output_path = output_filename if os.path.isabs(output_filename) else os.path.join(self.output_dir, output_filename)
        os.makedirs(os.path.dirname(output_path), exist_ok=True)
        duration = end_time - start_time

        if progress_callback:
            progress_callback(10.0, f"Analyzing video framing ({duration:.1f}s)...")

        filter_complex = []

        # Auto-detect facecam mode
        if mode in ["auto_split_facecam", "facecam_top_left", "facecam_top_right"]:
            face_info = self.face_detector.detect_facecam(video_path, start_time, duration)

            if face_info.get("detected"):
                fc_x = face_info["crop_x"]
                fc_y = face_info["crop_y"]
                fc_w = face_info["crop_w"]
                fc_h = face_info["crop_h"]
                logger.info(f"Applying auto-detected facecam at {face_info.get('position')}: x={fc_x}, y={fc_y}, w={fc_w}, h={fc_h}")

                # Top: Auto-detected facecam scaled to 1080x960
                # Bottom: Gameplay center scaled to 1080x960
                # vstack + stylish divider line
                filter_complex.append(
                    f"[0:v]crop={fc_w}:{fc_h}:{fc_x}:{fc_y},scale=1080:960:force_original_aspect_ratio=increase,crop=1080:960[facecam];"
                    f"[0:v]crop=iw*0.80:ih:iw*0.10:0,scale=1080:960:force_original_aspect_ratio=increase,crop=1080:960[gameplay];"
                    f"[facecam][gameplay]vstack[stacked];"
                    f"[stacked]drawbox=y=956:h=8:color=0x6366f1@0.9:t=fill[base]"
                )
                current_stream = "[base]"
            else:
                logger.info("No facecam detected in video. Falling back to blurred backdrop mode.")
                filter_complex.append(
                    "[0:v]scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,boxblur=25:5[bg];"
                    "[0:v]scale=1080:-2:flags=lanczos[fg];"
                    "[bg][fg]overlay=(W-w)/2:(H-h)/2[base]"
                )
                current_stream = "[base]"

        elif mode == "crop_center":
            filter_complex.append(
                "[0:v]crop=ih*(9/16):ih:(iw-ow)/2:0,scale=1080:1920:flags=lanczos[base]"
            )
            current_stream = "[base]"

        else: # blur_background
            filter_complex.append(
                "[0:v]scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,boxblur=25:5[bg];"
                "[0:v]scale=1080:-2:flags=lanczos[fg];"
                "[bg][fg]overlay=(W-w)/2:(H-h)/2[base]"
            )
            current_stream = "[base]"

        # Add series badge overlay if series_part is specified
        if series_part is not None:
            badge_text = f"PART {series_part}"
            if series_title:
                badge_text = f"{series_title[:16].upper()} - PART {series_part}"
            clean_badge = badge_text.replace("'", "").replace(":", "")
            filter_complex.append(
                f"{current_stream}drawtext=text='{clean_badge}':font='Montserrat':fontsize=42:fontcolor=0xFFFFFF:"
                f"box=1:boxcolor=0x1E1B4B@0.88:boxborderw=14:borderw=3:bordercolor=0x6366F1:x=(w-text_w)/2:y=50[badged]"
            )
            current_stream = "[badged]"

        # Add ASS subtitles filter if available
        if ass_subtitles_path and os.path.exists(ass_subtitles_path):
            clean_ass = ass_subtitles_path.replace("\\", "/").replace(":", r"\:")
            filter_complex.append(
                f"{current_stream}ass='{clean_ass}'[v]"
            )
            final_v_stream = "[v]"
        else:
            final_v_stream = current_stream

        full_filter = ";".join(filter_complex)

        cmd = [
            "ffmpeg",
            "-y",
            "-ss", str(start_time),
            "-to", str(end_time),
            "-i", video_path,
            "-filter_complex", full_filter,
            "-map", final_v_stream,
            "-map", "0:a?",
            "-c:v", "libx264",
            "-preset", "medium",
            "-crf", "18",
            "-pix_fmt", "yuv420p",
            "-c:a", "aac",
            "-b:a", "320k",
            "-ar", "48000",
            "-movflags", "+faststart",
            output_path
        ]

        logger.info(f"Running FFmpeg render: {' '.join(cmd)}")
        if progress_callback:
            progress_callback(30.0, "Encoding high quality 1080x1920 60fps video...")

        if cancel_check and cancel_check():
            raise InterruptedError("Export short stopped by user.")

        process = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            universal_newlines=True
        )

        if register_process:
            register_process(process)

        try:
            while process.poll() is None:
                if cancel_check and cancel_check():
                    logger.info("Cancellation detected during FFmpeg export. Terminating FFmpeg process...")
                    try:
                        process.kill()
                    except Exception:
                        pass
                    raise InterruptedError("Video export stopped by user.")
                time.sleep(0.15)
            stdout, stderr = process.communicate()
        finally:
            if unregister_process:
                unregister_process(process)

        if process.returncode != 0:
            logger.error(f"FFmpeg error: {stderr}")
            raise RuntimeError(f"FFmpeg export failed: {stderr[-500:] if len(stderr)>500 else stderr}")

        if progress_callback:
            progress_callback(100.0, f"Export complete: {output_filename}")

        return os.path.abspath(output_path)
