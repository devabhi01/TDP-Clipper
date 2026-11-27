import os
import logging
from typing import List, Dict, Any

logger = logging.getLogger("video_engine.subtitle_gen")

def format_ass_time(seconds: float) -> str:
    """Format seconds into ASS timestamp format: H:MM:SS.cc"""
    h = int(seconds // 3600)
    m = int((seconds % 3600) // 60)
    s = int(seconds % 60)
    cs = int(round((seconds - int(seconds)) * 100))
    if cs >= 100:
        cs = 99
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"

class SubtitleGenerator:
    """
    Generates viral TikTok/YouTube Shorts style ASS subtitles with animated word highlights.
    Optimized for high retention with 2-3 word punchy bursts and precise facecam-relative positioning.
    """
    def __init__(self, font_name: str = "Montserrat", font_size: int = 62):
        self.font_name = font_name
        self.font_size = font_size

    def generate_ass(
        self,
        clip_start: float,
        clip_end: float,
        transcription_segments: List[Dict[str, Any]],
        output_ass_path: str,
        position: str = "near_facecam",
        speed: float = 1.0
    ) -> str:
        """
        Generate ASS file for the specific clip time window.
        - position: 'near_facecam' (Y~940, directly below streamer facecam),
                    'middle' (Y~1100),
                    'bottom' (Y~1500).
        - Words are grouped into fast 2-3 word chunks with active punchy yellow glow.
        """
        # In PlayResY=1920 with Alignment=2 (bottom-center), MarginV is offset from the bottom:
        # near_facecam: 1920 - 940 = 980 (sits right at bottom of facecam / upper divider)
        # middle: 1920 - 1100 = 820
        # bottom: 1920 - 1520 = 400
        position_margins = {
            "near_facecam": 980,
            "middle": 820,
            "bottom": 400
        }
        margin_v = position_margins.get(str(position).lower(), 980)

        header = f"""[Script Info]
Title: Viral YouTube Shorts Captions
ScriptType: v4.00+
PlayResX: 1080
PlayResY: 1920
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: ViralDefault,{self.font_name},{self.font_size},&H00FFFFFF,&H0000FFFF,&H00000000,&H90000000,-1,0,0,0,100,100,1,0,1,5.5,2.5,2,40,40,{margin_v},1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
        events = []

        safe_speed = max(0.75, min(1.35, float(speed or 1.0)))

        # Filter words within the clip range
        clip_words = []
        for seg in transcription_segments:
            for w in seg.get("words", []):
                w_start = w["start"]
                w_end = w["end"]
                if w_end >= clip_start and w_start <= clip_end:
                    # Adjust timestamp relative to clip start and playback speed
                    rel_start = max(0.0, (w_start - clip_start) / safe_speed)
                    rel_end = min((clip_end - clip_start) / safe_speed, (w_end - clip_start) / safe_speed)
                    clean_word = w["word"].strip().upper()
                    if clean_word and rel_end > rel_start:
                        clip_words.append({
                            "word": clean_word,
                            "start": rel_start,
                            "end": rel_end
                        })

        # Group words into fast, punchy chunks of 2 to 3 words
        chunk_size = 3
        for i in range(0, len(clip_words), chunk_size):
            chunk = clip_words[i : i + chunk_size]

            # For each active word inside this chunk, emit an event where that word is highlighted
            for active_idx, target_word in enumerate(chunk):
                w_start = target_word["start"]
                if active_idx + 1 < len(chunk):
                    # Cap hold during long speech pauses so captions don't freeze in silence
                    w_end = min(chunk[active_idx + 1]["start"], target_word["end"] + 0.35)
                else:
                    w_end = target_word["end"]

                if w_end <= w_start:
                    w_end = w_start + 0.25

                # Highlight active word with bold bright gold/yellow and scale punch
                line_parts = []
                for idx, w in enumerate(chunk):
                    if idx == active_idx:
                        # Bright Yellow/Gold punch pop
                        line_parts.append(r"{\c&H0000FFFF&\fscx112\fscy112\b1}" + w["word"] + r"{\r}")
                    else:
                        # Crisp white bold
                        line_parts.append(r"{\c&H00FFFFFF&\fscx100\fscy100\b1}" + w["word"] + r"{\r}")

                dialogue_text = " ".join(line_parts)
                start_str = format_ass_time(w_start)
                end_str = format_ass_time(w_end)

                events.append(f"Dialogue: 0,{start_str},{end_str},ViralDefault,,0,0,0,,{dialogue_text}")

        with open(output_ass_path, "w", encoding="utf-8") as f:
            f.write(header + "\n".join(events) + "\n")

        return output_ass_path
