import os
import re
import logging
from typing import List, Dict, Any

logger = logging.getLogger("video_engine.subtitle_gen")

POWER_WORDS = {
    "OMG", "WTF", "NO", "WAY", "INSANE", "CRAZY", "CLUTCH", "DEAD", "KILLED",
    "WASTED", "BUSTED", "MILLION", "BILLION", "POLICE", "BOOM", "WAIT", "SECRET",
    "BHAI", "OP", "KHATAM", "MAR", "GAYA", "BAWAAL", "POPAT", "HACKER", "GLITCH",
    "IMPOSSIBLE", "UNBELIEVABLE", "FINALLY", "NEVER", "ALWAYS", "STOP", "RUN"
}


def format_ass_time(seconds: float) -> str:
    """Format seconds into ASS timestamp format: H:MM:SS.cc"""
    seconds = max(0.0, float(seconds))
    h = int(seconds // 3600)
    m = int((seconds % 3600) // 60)
    s = int(seconds % 60)
    cs = int(round((seconds - int(seconds)) * 100))
    if cs >= 100:
        cs = 99
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"


class SubtitleGenerator:
    """
    Generates viral TikTok/YouTube Shorts style ASS subtitles with animated word highlights,
    smart phrase/pause chunking, power-word color pops, and facecam-relative positioning.
    """
    def __init__(self, font_name: str = "Montserrat", font_size: int = 68):
        self.font_name = font_name
        self.font_size = font_size

    def _clean_word_text(self, raw: str) -> str:
        # Remove ASS override braces and stray leading punctuation while keeping ! ? '
        cleaned = raw.replace("{", "").replace("}", "").strip().upper()
        cleaned = re.sub(r"^[,.;:]+", "", cleaned)
        return cleaned

    def _build_smart_chunks(
        self,
        clip_words: List[Dict[str, Any]],
        max_words: int = 3,
        max_chars: int = 20,
        pause_split_sec: float = 0.65
    ) -> List[List[Dict[str, Any]]]:
        """Group words into natural 1-3 word bursts, splitting on pauses, sentence ends, or line width."""
        chunks: List[List[Dict[str, Any]]] = []
        current: List[Dict[str, Any]] = []
        current_chars = 0

        for w in clip_words:
            word_str = w["word"]
            if current:
                gap = w["start"] - current[-1]["end"]
                prev_ended_sentence = current[-1]["word"].endswith((".", "!", "?", "।"))
                would_exceed = (len(current) >= max_words) or (current_chars + 1 + len(word_str) > max_chars)
                if gap > pause_split_sec or prev_ended_sentence or would_exceed:
                    chunks.append(current)
                    current = []
                    current_chars = 0

            current.append(w)
            current_chars += (1 if current_chars > 0 else 0) + len(word_str)

        if current:
            chunks.append(current)
        return chunks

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
        """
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
WrapStyle: 2
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: ViralDefault,{self.font_name},{self.font_size},&H00FFFFFF,&H0000FFFF,&H00000000,&HB0000000,-1,0,0,0,100,100,1.5,0,1,6.5,3.5,2,60,60,{margin_v},1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
        events = []
        safe_speed = max(0.75, min(1.35, float(speed or 1.0)))
        scaled_clip_dur = (clip_end - clip_start) / safe_speed

        # Collect word-level timings (with segment interpolation fallback if word timings missing)
        clip_words: List[Dict[str, Any]] = []
        for seg in transcription_segments:
            words = seg.get("words") or []
            if not words and seg.get("text"):
                tokens = seg["text"].strip().split()
                if tokens and seg["end"] > seg["start"]:
                    step = (seg["end"] - seg["start"]) / len(tokens)
                    words = [
                        {"word": tok, "start": seg["start"] + idx * step, "end": seg["start"] + (idx + 1) * step}
                        for idx, tok in enumerate(tokens)
                    ]

            for w in words:
                w_start = w["start"]
                w_end = w["end"]
                if w_end >= clip_start and w_start <= clip_end:
                    rel_start = max(0.0, (w_start - clip_start) / safe_speed)
                    rel_end = min(scaled_clip_dur, (w_end - clip_start) / safe_speed)
                    clean_word = self._clean_word_text(w["word"])
                    if clean_word and rel_end > rel_start:
                        clip_words.append({
                            "word": clean_word,
                            "start": rel_start,
                            "end": rel_end
                        })

        chunks = self._build_smart_chunks(clip_words)

        for chunk in chunks:
            for active_idx, target_word in enumerate(chunk):
                w_start = target_word["start"]
                if active_idx + 1 < len(chunk):
                    w_end = min(chunk[active_idx + 1]["start"], target_word["end"] + 0.35)
                else:
                    w_end = target_word["end"]

                if w_end <= w_start:
                    w_end = w_start + 0.25

                line_parts = []
                for idx, w in enumerate(chunk):
                    bare = re.sub(r"[^A-Z0-9]", "", w["word"])
                    if idx == active_idx:
                        # Power words pop in electric green; standard active words pop in bright gold/yellow
                        active_color = r"&H0055FF55&" if bare in POWER_WORDS else r"&H0000FFFF&"
                        line_parts.append(
                            r"{\c" + active_color + r"\fscx104\fscy104\t(0,70,\fscx116\fscy116)\b1}"
                            + w["word"] + r"{\r}"
                        )
                    else:
                        line_parts.append(r"{\c&H00FFFFFF&\fscx100\fscy100\b1}" + w["word"] + r"{\r}")

                dialogue_text = " ".join(line_parts)
                events.append(
                    f"Dialogue: 0,{format_ass_time(w_start)},{format_ass_time(w_end)},ViralDefault,,0,0,0,,{dialogue_text}"
                )

        os.makedirs(os.path.dirname(os.path.abspath(output_ass_path)), exist_ok=True)
        with open(output_ass_path, "w", encoding="utf-8") as f:
            f.write(header + "\n".join(events) + "\n")

        return output_ass_path
