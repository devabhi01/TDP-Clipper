import os
import subprocess
import logging
from typing import Optional

logger = logging.getLogger("video_engine.thumbnail_gen")

class ThumbnailGenerator:
    def __init__(self, output_dir: str = "outputs"):
        self.output_dir = output_dir
        os.makedirs(self.output_dir, exist_ok=True)

    def generate_short_thumbnail(
        self,
        video_path: str,
        timestamp: float,
        headline: str,
        output_filename: str
    ) -> str:
        """
        Extract a high quality 1080x1920 frame from video and optionally render
        a bold viral headline banner (yellow text with dark outline/box).
        """
        output_path = output_filename if os.path.isabs(output_filename) else os.path.join(self.output_dir, output_filename)
        os.makedirs(os.path.dirname(output_path), exist_ok=True)
        clean_headline = headline.replace("'", "").replace(":", "").replace('"', '').upper()[:40]

        # Drawtext filter with bold font, yellow text, black border, centered upper-middle
        # Handle fallback if font is not found
        filter_str = (
            "scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,"
            f"drawtext=text='{clean_headline}':font='Montserrat':fontsize=72:fontcolor=0xFFE600:"
            "borderw=8:bordercolor=black:x=(w-text_w)/2:y=(h*0.35)"
        )

        cmd = [
            "ffmpeg",
            "-y",
            "-ss", str(timestamp),
            "-i", video_path,
            "-vf", filter_str,
            "-vframes", "1",
            "-q:v", "2",
            output_path
        ]

        logger.info(f"Generating thumbnail at {timestamp}s with headline '{clean_headline}'")
        res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)

        # Fallback to simple frame extraction if drawtext font issue occurs
        if res.returncode != 0:
            cmd_simple = [
                "ffmpeg",
                "-y",
                "-ss", str(timestamp),
                "-i", video_path,
                "-vf", "scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920",
                "-vframes", "1",
                "-q:v", "2",
                output_path
            ]
            subprocess.run(cmd_simple, stdout=subprocess.PIPE, stderr=subprocess.PIPE)

        return os.path.abspath(output_path)
