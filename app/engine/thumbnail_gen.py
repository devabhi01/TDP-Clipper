import os
import textwrap
import subprocess
import logging
from typing import Optional, List
import cv2
import numpy as np

logger = logging.getLogger("video_engine.thumbnail_gen")


class ThumbnailGenerator:
    def __init__(self, output_dir: str = "outputs"):
        self.output_dir = output_dir
        os.makedirs(self.output_dir, exist_ok=True)

    def _pick_sharpest_frame(self, video_path: str, target_ts: float) -> Optional[np.ndarray]:
        """
        Sample frames around target_ts and return the sharpest, most vibrant frame
        (avoids blurry motion-transition or near-black frames).
        """
        cap = cv2.VideoCapture(video_path)
        if not cap.isOpened():
            return None

        fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
        total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
        duration = total_frames / fps if total_frames > 0 else max(5.0, target_ts + 3.0)

        offsets = [0.0, -1.5, 1.5, -3.0, 3.0, 0.7]
        best_frame = None
        best_score = -1.0

        for off in offsets:
            t = max(0.2, min(max(0.2, duration - 0.2), target_ts + off))
            cap.set(cv2.CAP_PROP_POS_FRAMES, int(t * fps))
            ret, frame = cap.read()
            if not ret or frame is None:
                continue

            gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
            brightness = float(np.mean(gray))
            if brightness < 18.0:
                continue  # skip near-black frames

            sharpness = float(cv2.Laplacian(gray, cv2.CV_64F).var())
            hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)
            saturation = float(np.mean(hsv[:, :, 1]))
            score = sharpness * (1.0 + saturation / 255.0)

            if score > best_score:
                best_score = score
                best_frame = frame

        cap.release()
        return best_frame

    def _enhance_background(self, frame: np.ndarray) -> np.ndarray:
        """
        Resize/crop to 1080x1920, apply vibrant color pop + unsharp mask + dark vignette/scrim
        so headline text pops cleanly.
        """
        h, w = frame.shape[:2]
        target_w, target_h = 1080, 1920
        scale = max(target_w / w, target_h / h)
        new_w, new_h = int(round(w * scale)), int(round(h * scale))
        resized = cv2.resize(frame, (new_w, new_h), interpolation=cv2.INTER_LANCZOS4)

        x0 = max(0, (new_w - target_w) // 2)
        y0 = max(0, (new_h - target_h) // 2)
        canvas = resized[y0:y0 + target_h, x0:x0 + target_w].copy()

        # Subtle unsharp mask for crisp thumbnail detail
        blurred = cv2.GaussianBlur(canvas, (0, 0), 2.0)
        canvas = cv2.addWeighted(canvas, 1.25, blurred, -0.25, 0)

        # Vibrant saturation + contrast boost in HSV/float
        hsv = cv2.cvtColor(canvas, cv2.COLOR_BGR2HSV).astype(np.float32)
        hsv[:, :, 1] = np.clip(hsv[:, :, 1] * 1.22, 0, 255)
        hsv[:, :, 2] = np.clip(hsv[:, :, 2] * 1.05, 0, 255)
        canvas = cv2.cvtColor(hsv.astype(np.uint8), cv2.COLOR_HSV2BGR)

        # Dark gradient scrim behind upper-middle & lower-third text + subtle edge vignette
        overlay = canvas.copy()
        # Top/upper-middle darkening band for headline readability
        for y in range(260, 920):
            alpha = 0.42 * np.sin(np.pi * (y - 260) / (920 - 260))
            overlay[y, :] = (overlay[y, :].astype(np.float32) * (1.0 - alpha)).astype(np.uint8)
        # Subtle bottom gradient
        for y in range(1500, 1920):
            alpha = 0.45 * ((y - 1500) / 420.0)
            overlay[y, :] = (overlay[y, :].astype(np.float32) * (1.0 - alpha)).astype(np.uint8)

        # Sleek accent border frame (bright yellow/indigo edge)
        cv2.rectangle(overlay, (10, 10), (target_w - 11, target_h - 11), (0, 230, 255), 8)
        return overlay

    def _sanitize_drawtext(self, text: str) -> str:
        return (
            text.replace("\\", "")
            .replace("'", "")
            .replace('"', "")
            .replace(":", " -")
            .replace("%", "")
            .strip()
        )

    def generate_short_thumbnail(
        self,
        video_path: str,
        timestamp: float,
        headline: str,
        output_filename: str,
        badge_text: Optional[str] = None
    ) -> str:
        """
        Generate an eye-catching 1080x1920 YouTube Shorts thumbnail:
        - Picks the sharpest, most vibrant frame near timestamp
        - Applies color pop, vignette & text-readability scrim
        - Wraps headline into punchy multi-line bold yellow/white typography
        - Optional top pill badge (e.g. PART 1 / VIRAL CLIP)
        """
        output_path = output_filename if os.path.isabs(output_filename) else os.path.join(self.output_dir, output_filename)
        os.makedirs(os.path.dirname(output_path), exist_ok=True)

        temp_bg = output_path + ".bg.jpg"
        frame = self._pick_sharpest_frame(video_path, timestamp)
        if frame is not None:
            enhanced = self._enhance_background(frame)
            cv2.imwrite(temp_bg, enhanced, [cv2.IMWRITE_JPEG_QUALITY, 95])
            input_source = temp_bg
            pre_vf = ""
        else:
            input_source = video_path
            pre_vf = "scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,eq=saturation=1.20:contrast=1.08,"

        raw_headline = self._sanitize_drawtext(headline or "MUST WATCH!").upper()[:54]
        wrapped_lines: List[str] = textwrap.wrap(raw_headline, width=16)[:3] or ["MUST WATCH!"]

        draw_filters = []
        if badge_text:
            clean_badge = self._sanitize_drawtext(badge_text).upper()[:24]
            draw_filters.append(
                f"drawtext=text='{clean_badge}':font='Montserrat':fontsize=44:fontcolor=0xFFFFFF:"
                "box=1:boxcolor=0xEF4444@0.95:boxborderw=18:borderw=3:bordercolor=0x000000:"
                "x=(w-text_w)/2:y=190"
            )

        # Render multi-line headline centered in upper-middle high-visibility zone
        line_height = 96
        start_y = 380 if len(wrapped_lines) <= 2 else 330
        for idx, line in enumerate(wrapped_lines):
            # Alternate bright yellow & crisp white for high-CTR visual contrast
            color = "0xFFE600" if idx % 2 == 0 else "0xFFFFFF"
            y_pos = start_y + (idx * line_height)
            draw_filters.append(
                f"drawtext=text='{line}':font='Montserrat':fontsize=82:fontcolor={color}:"
                "borderw=10:bordercolor=0x000000:shadowx=5:shadowy=5:shadowcolor=0x000000@0.85:"
                f"x=(w-text_w)/2:y={y_pos}"
            )

        filter_str = pre_vf + ",".join(draw_filters)

        cmd = ["ffmpeg", "-y"]
        if frame is None:
            cmd.extend(["-ss", str(max(0.2, timestamp))])
        cmd.extend([
            "-i", input_source,
            "-vf", filter_str,
            "-vframes", "1",
            "-q:v", "2",
            output_path
        ])

        logger.info(f"Generating attractive thumbnail at {timestamp:.1f}s with headline '{raw_headline}'")
        res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)

        # Fallback if font lookup fails
        if res.returncode != 0:
            logger.warning(f"Thumbnail drawtext fallback triggered: {res.stderr.decode('utf-8', errors='ignore')[-200:]}")
            if frame is not None and os.path.exists(temp_bg):
                os.replace(temp_bg, output_path)
            else:
                subprocess.run([
                    "ffmpeg", "-y", "-ss", str(max(0.2, timestamp)), "-i", video_path,
                    "-vf", "scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920",
                    "-vframes", "1", "-q:v", "2", output_path
                ], stdout=subprocess.PIPE, stderr=subprocess.PIPE)

        if os.path.exists(temp_bg):
            try:
                os.remove(temp_bg)
            except Exception:
                pass

        return os.path.abspath(output_path)
