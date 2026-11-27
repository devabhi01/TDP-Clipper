import os
import textwrap
import subprocess
import logging
from typing import Optional, List, Dict, Any
import cv2
import numpy as np

logger = logging.getLogger("video_engine.thumbnail_gen")

STYLE_PRESETS: Dict[str, Dict[str, Any]] = {
    "gaming_hype": {
        "sat": 1.30,
        "val": 1.06,
        "zoom": 1.06,
        "scrim_alpha": 0.45,
        "border_bgr": (0, 230, 255),      # Bright Yellow border
        "border_w": 10,
        "badge_bg": "0xEF4444@0.95",       # Red pill
        "line_colors": ["0xFFE600", "0xFFFFFF"],
        "default_badge": "VIRAL CLIP",
    },
    "podcast_clean": {
        "sat": 1.12,
        "val": 1.04,
        "zoom": 1.02,
        "scrim_alpha": 0.40,
        "border_bgr": (241, 102, 99),     # Indigo accent border
        "border_w": 6,
        "badge_bg": "0x4F46E5@0.95",       # Indigo pill
        "line_colors": ["0xFFFFFF", "0x38BDF8"],
        "default_badge": "PODCAST",
    },
    "reaction_shock": {
        "sat": 1.26,
        "val": 1.08,
        "zoom": 1.10,                      # Closer reaction zoom
        "scrim_alpha": 0.46,
        "border_bgr": (68, 68, 239),       # High-urgency Red border
        "border_w": 10,
        "badge_bg": "0xDC2626@0.95",       # Urgent Red pill
        "line_colors": ["0xFFE600", "0xFF4D4D"],
        "default_badge": "NO WAY!",
    },
    "cinematic_drama": {
        "sat": 0.96,
        "val": 0.98,
        "zoom": 1.04,
        "scrim_alpha": 0.52,
        "border_bgr": (21, 204, 250),      # Gold accent
        "border_w": 6,
        "badge_bg": "0x1E293B@0.95",       # Dark Slate pill
        "line_colors": ["0xFACC15", "0xFFFFFF"],
        "default_badge": "MUST WATCH",
    },
}


class ThumbnailGenerator:
    def __init__(self, output_dir: str = "outputs"):
        self.output_dir = output_dir
        os.makedirs(self.output_dir, exist_ok=True)
        cascade_path = os.path.join(cv2.data.haarcascades, "haarcascade_frontalface_alt2.xml")
        if not os.path.exists(cascade_path):
            cascade_path = os.path.join(cv2.data.haarcascades, "haarcascade_frontalface_default.xml")
        self.face_cascade = cv2.CascadeClassifier(cascade_path) if os.path.exists(cascade_path) else None

    def resolve_trend_style(
        self,
        requested_style: str = "auto",
        framing_mode: str = "auto_split_facecam",
        title: str = "",
        is_live: bool = False
    ) -> str:
        """Pick the best trending thumbnail style for the video's niche & audience."""
        if requested_style and requested_style in STYLE_PRESETS:
            return requested_style

        ctx = title.lower()
        if framing_mode == "podcast_split" or any(k in ctx for k in ["podcast", "interview", "episode", "talk", "ep."]):
            return "podcast_clean"
        if is_live or any(k in ctx for k in ["react", "reaction", "live", "stream", "roast", "funny"]):
            return "reaction_shock"
        if any(k in ctx for k in ["story", "explained", "documentary", "mystery", "cinematic", "trailer"]):
            return "cinematic_drama"
        return "gaming_hype"

    def _pick_best_frame(self, video_path: str, target_ts: float) -> Optional[np.ndarray]:
        """
        Sample frames around target_ts and select the sharpest, most vibrant frame,
        giving a strong CTR boost to frames where a human face/reaction is clearly visible.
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
                continue

            sharpness = float(cv2.Laplacian(gray, cv2.CV_64F).var())
            hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)
            saturation = float(np.mean(hsv[:, :, 1]))

            face_boost = 1.0
            if self.face_cascade is not None and not self.face_cascade.empty():
                small = cv2.resize(gray, (0, 0), fx=0.5, fy=0.5)
                faces = self.face_cascade.detectMultiScale(small, scaleFactor=1.15, minNeighbors=4, minSize=(28, 28))
                if len(faces) > 0:
                    face_boost = 1.45

            score = sharpness * (1.0 + saturation / 255.0) * face_boost
            if score > best_score:
                best_score = score
                best_frame = frame

        cap.release()
        return best_frame

    def _enhance_background(self, frame: np.ndarray, preset: Dict[str, Any]) -> np.ndarray:
        """
        Resize/crop to 1080x1920 with style-matched zoom, color pop, unsharp detail,
        gradient readability scrim, and accent border.
        """
        h, w = frame.shape[:2]
        target_w, target_h = 1080, 1920
        zoom = float(preset.get("zoom", 1.04))
        scale = max(target_w / w, target_h / h) * zoom
        new_w, new_h = int(round(w * scale)), int(round(h * scale))
        resized = cv2.resize(frame, (new_w, new_h), interpolation=cv2.INTER_LANCZOS4)

        x0 = max(0, (new_w - target_w) // 2)
        y0 = max(0, (new_h - target_h) // 2)
        canvas = resized[y0:y0 + target_h, x0:x0 + target_w].copy()

        # Subtle unsharp mask for crisp thumbnail detail
        blurred = cv2.GaussianBlur(canvas, (0, 0), 2.0)
        canvas = cv2.addWeighted(canvas, 1.25, blurred, -0.25, 0)

        # Style-matched color grading
        hsv = cv2.cvtColor(canvas, cv2.COLOR_BGR2HSV).astype(np.float32)
        hsv[:, :, 1] = np.clip(hsv[:, :, 1] * float(preset["sat"]), 0, 255)
        hsv[:, :, 2] = np.clip(hsv[:, :, 2] * float(preset["val"]), 0, 255)
        canvas = cv2.cvtColor(hsv.astype(np.uint8), cv2.COLOR_HSV2BGR)

        # Dark gradient scrim behind upper-middle & lower-third text
        overlay = canvas.copy()
        scrim_alpha = float(preset["scrim_alpha"])
        for y in range(240, 940):
            alpha = scrim_alpha * np.sin(np.pi * (y - 240) / (940 - 240))
            overlay[y, :] = (overlay[y, :].astype(np.float32) * (1.0 - alpha)).astype(np.uint8)
        for y in range(1500, 1920):
            alpha = 0.45 * ((y - 1500) / 420.0)
            overlay[y, :] = (overlay[y, :].astype(np.float32) * (1.0 - alpha)).astype(np.uint8)

        bw = int(preset["border_w"])
        cv2.rectangle(overlay, (bw, bw), (target_w - bw - 1, target_h - bw - 1), preset["border_bgr"], bw)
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
        badge_text: Optional[str] = None,
        style: str = "gaming_hype"
    ) -> str:
        """
        Generate an eye-catching, trend- and audience-tailored 1080x1920 YouTube Shorts thumbnail.
        """
        output_path = output_filename if os.path.isabs(output_filename) else os.path.join(self.output_dir, output_filename)
        os.makedirs(os.path.dirname(output_path), exist_ok=True)

        preset = STYLE_PRESETS.get(style, STYLE_PRESETS["gaming_hype"])
        temp_bg = output_path + ".bg.jpg"
        frame = self._pick_best_frame(video_path, timestamp)

        if frame is not None:
            enhanced = self._enhance_background(frame, preset)
            cv2.imwrite(temp_bg, enhanced, [cv2.IMWRITE_JPEG_QUALITY, 95])
            input_source = temp_bg
            pre_vf = ""
        else:
            input_source = video_path
            pre_vf = f"scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,eq=saturation={preset['sat']}:contrast=1.08,"

        raw_headline = self._sanitize_drawtext(headline or "MUST WATCH!").upper()[:54]
        wrapped_lines: List[str] = textwrap.wrap(raw_headline, width=16)[:3] or ["MUST WATCH!"]

        draw_filters = []
        effective_badge = badge_text or preset["default_badge"]
        if effective_badge:
            clean_badge = self._sanitize_drawtext(effective_badge).upper()[:24]
            draw_filters.append(
                f"drawtext=text='{clean_badge}':font='Montserrat':fontsize=44:fontcolor=0xFFFFFF:"
                f"box=1:boxcolor={preset['badge_bg']}:boxborderw=18:borderw=3:bordercolor=0x000000:"
                "x=(w-text_w)/2:y=190"
            )

        line_height = 96
        start_y = 380 if len(wrapped_lines) <= 2 else 330
        line_colors = preset["line_colors"]
        for idx, line in enumerate(wrapped_lines):
            color = line_colors[idx % len(line_colors)]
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

        logger.info(f"Generating '{style}' thumbnail at {timestamp:.1f}s with headline '{raw_headline}'")
        res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)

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

        # Enforce YouTube Data API / Studio 2 MB max thumbnail size limit
        if os.path.exists(output_path) and os.path.getsize(output_path) > 1_900_000:
            img = cv2.imread(output_path)
            if img is not None:
                cv2.imwrite(output_path, img, [cv2.IMWRITE_JPEG_QUALITY, 85])

        return os.path.abspath(output_path)
