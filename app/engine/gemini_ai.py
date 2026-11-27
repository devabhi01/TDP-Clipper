import os
import json
import logging
import requests
from typing import List, Dict, Any, Optional

logger = logging.getLogger("video_engine.gemini_ai")

class GeminiViralAnalyzer:
    def __init__(self, api_key: Optional[str] = None):
        self.api_key = api_key or os.getenv("GEMINI_API_KEY", "").strip()

    def is_available(self) -> bool:
        return bool(self.api_key)

    def analyze_viral_clips(
        self,
        video_title: str,
        total_duration: float,
        transcription_segments: List[Dict[str, Any]],
        num_clips: int = 3,
        model_name: str = "gemini-2.5-flash",
        series_mode: bool = False,
        custom_prompt: Optional[str] = None
    ) -> List[Dict[str, Any]]:
        """
        Use Google Gemini AI to analyze transcript, pinpoint peak viral moments,
        and generate optimized titles, descriptions, hashtags, and thumbnail suggestions.
        Supports single virality or episodic multi-part series (Part 1, Part 2, ...).
        """
        if not self.is_available():
            raise ValueError("GEMINI_API_KEY is not configured.")

        # Prepare a compact representation of transcript with timestamps
        transcript_lines = []
        for s in transcription_segments:
            start_m = int(s["start"] // 60)
            start_s = int(s["start"] % 60)
            transcript_lines.append(f"[{start_m:02d}:{start_s:02d}] {s['text']}")

        compact_transcript = "\n".join(transcript_lines)
        # Limit transcript length if exceptionally long
        if len(compact_transcript) > 60000:
            compact_transcript = compact_transcript[:60000] + "\n...[truncated]"

        series_instructions = ""
        if series_mode:
            series_instructions = f"""
IMPORTANT - EPISODIC SERIES MODE:
This is an official multi-part episodic series for YouTube Shorts / TikTok.
- Select {num_clips} continuous story parts ordered chronologically from beginning to end.
- Prefix every clip title with "[Part 1]", "[Part 2]", ... up to "[Part {num_clips}]".
- Make descriptions encourage viewers to watch the next part (e.g. "Follow for Part 2!").
- Include #Part1, #Series, etc. in hashtags.
"""

        custom_instructions = ""
        if custom_prompt and custom_prompt.strip():
            custom_instructions = f"""
USER CUSTOM PROMPT (HIGHEST PRIORITY — FOLLOW THIS EXACTLY):
"{custom_prompt.strip()}"
- Select the exact moment(s) from the transcript that best fulfill this user prompt.
- Tailor the clip boundaries, title, description, thumbnail headline, and "edit_plan" to match what the user asked for.
- If the user asked for fast pacing, set edit_plan.speed between 1.08 and 1.25 (default 1.0).
- Set edit_plan.color_grade to one of: "none", "vibrant", "cinematic", "high_contrast".
- Set edit_plan.zoom_punch to true if dynamic zoom/punch energy fits the prompt.
- Set edit_plan.hook_overlay to a short 2-5 word top banner text if requested or impactful (otherwise "").
"""

        prompt = f"""You are a master YouTube Shorts and TikTok viral content strategist and video editor.
Your mission is to analyze this video transcript and pinpoint the TOP {num_clips} most viral, high-retention clips.
{series_instructions}
{custom_instructions}
VIDEO TITLE: "{video_title}"
TOTAL DURATION: {total_duration:.1f} seconds

TRANSCRIPT WITH TIMESTAMPS:
{compact_transcript}

CRITICAL RULES FOR 2026 YOUTUBE SHORTS ALGORITHM & PEAK RETENTION:
1. Target clip duration: 25 to 50 seconds (STRICT MAX: 60 seconds, unless user prompt specifies otherwise). Aim for 65%+ retention on <30s clips and 50%+ on 30-50s clips.
2. THE 1-SECOND SCROLL-STOPPER (SWIPE-AWAY PREVENTION - MANDATORY): YouTube Shorts' #1 gate is "Viewed vs. Swiped away". The clip MUST start on an immediate scroll-stopping hook in the very first 1-2 seconds (a provocative question, intense reaction, shock, or high-stakes statement). NEVER start on an intro, silence, loading screen, or slow buildup.
3. STORY ARC, GENUINE SATISFACTION & REWATCH VALUE: YouTube prioritizes viewer satisfaction, shares, and genuine rewatches over raw clicks or artificially padded loops. Each clip must deliver a complete, satisfying mini-story payoff:
   - High-Stakes Action / Crazy Stunt (chasing, stealing cars, police escape, glitch)
   - Hilarious Fail / Blunder (instant karma, scream, funny bug, unexpected death)
   - Shocking Reaction / Mystery (secret location, unbelievable discovery)
   - God-Tier Clutch / Skill (insane aim, impossible escape)
4. ORIGINALITY & VALUE-ADD FRAMING: To align with YouTube's 2026 originality standards, prioritize moments with strong creator personality, unique reactions, or commentary rather than passive/repetitive footage. When helpful for context, populate edit_plan.hook_overlay with a short 2-5 word framing hook.
5. CLEAN BOUNDARIES: Do NOT cut mid-sentence or mid-word. Start right as the reaction/thought begins, and end cleanly right after the punchline, climax, or natural loop-back point.
6. MULTILINGUAL & SLANG UNDERSTANDING: Fully recognize gaming slang and reactions in English, Hindi, and Hinglish (e.g. "bhai", "op", "khatam", "bhenchod", "mar gaya", "clutch", "headshot", "wtf", "no way").
7. HONEST HIGH-WATCH-TIME-SHARE TITLES (NO EMPTY CLICKBAIT): Create punchy titles (under 50 chars) with power words, curiosity gaps, and 1-2 emojis that accurately reflect the payoff so viewers do not bounce early (e.g. "HE REALLY TRIED THIS IN GTA 6?! 💀", "THE MOST ILLEGAL CAR IN GTA 6 🏎️💨").
8. HIGH-ENGAGEMENT DESCRIPTIONS & TARGETED HASHTAGS:
   - Write a 3-line description: (1) punchy curiosity hook referencing what happens in the clip, (2) brief context + shoutout/series note, (3) comment-bait CTA question ("What would you do? 👇") followed by relevant hashtags.
   - Generate 6 to 9 targeted hashtags mixing broad discovery tags (#Shorts #YouTubeShorts #Viral) with specific game/creator/topic tags extracted from the video title and clip content.
   - Make "thumbnail_headline" a super punchy 2 to 5 word ALL-CAPS hook (e.g. "NO WAY HE ESCAPED!", "WAIT FOR THE END!").

Provide your response strictly as valid JSON in the following format:
{{
  "clips": [
    {{
      "start": 12.5,
      "end": 48.0,
      "title": "{"[Part 1] " if series_mode else ""}HE REALLY DID THIS IN GTA 6?! 😱",
      "description": "Watch this insane moment where everything went crazy! What would you do in this situation? Let me know in the comments! 👇",
      "hashtags": ["#Shorts", "#GTA6", "#Gaming", "#Viral", "#Gamer", "#FunnyMoments"],
      "thumbnail_timestamp": 25.0,
      "thumbnail_headline": "{"PART 1: " if series_mode else ""}NO WAY HE DID THIS!",
      "thumbnail_style": "gaming_hype",
      "thumbnail_badge": "VIRAL CLIP",
      "reason": "Immediate high-stakes hook followed by unexpected climax and hilarious reaction",
      "edit_plan": {{
        "speed": 1.0,
        "color_grade": "none",
        "zoom_punch": false,
        "hook_overlay": ""
      }}
    }}
  ]
}}
"""

        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_name}:generateContent?key={self.api_key}"
        payload = {
            "contents": [
                {
                    "parts": [{"text": prompt}]
                }
            ],
            "generationConfig": {
                "temperature": 0.4,
                "responseMimeType": "application/json"
            }
        }

        logger.info(f"Sending transcript to Gemini API ({model_name})...")
        response = requests.post(url, json=payload, timeout=60)

        if response.status_code != 200:
            logger.error(f"Gemini API returned status {response.status_code}: {response.text}")
            # Try fallback to gemini-1.5-flash if 2.5 is unavailable
            if "not found" in response.text.lower() or response.status_code == 404:
                url_fallback = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-1.5-flash:generateContent?key={self.api_key}"
                logger.info("Falling back to gemini-1.5-flash...")
                response = requests.post(url_fallback, json=payload, timeout=60)

            if response.status_code != 200:
                raise RuntimeError(f"Gemini API error ({response.status_code}): {response.text}")

        res_json = response.json()
        raw_text = res_json["candidates"][0]["content"]["parts"][0]["text"]

        data = json.loads(raw_text)
        clips = data.get("clips", [])

        # Validate and sanitize clip boundaries
        validated_clips = []
        for idx, c in enumerate(clips):
            start = max(0.0, float(c.get("start", 0.0)))
            end = min(total_duration, float(c.get("end", start + 45.0)))
            if end <= start:
                end = min(total_duration, start + 45.0)
            dur = end - start
            if dur > 60.0:
                end = start + 55.0
                dur = 55.0

            thumb_time = float(c.get("thumbnail_timestamp", start + (dur / 2.0)))
            if thumb_time < start or thumb_time > end:
                thumb_time = start + (dur / 2.0)

            raw_edit = c.get("edit_plan") or {}
            try:
                speed = round(max(0.75, min(1.35, float(raw_edit.get("speed", 1.0)))), 2)
            except (TypeError, ValueError):
                speed = 1.0
            color_grade = str(raw_edit.get("color_grade", "none")).lower()
            if color_grade not in {"none", "vibrant", "cinematic", "high_contrast"}:
                color_grade = "none"

            clip_dict = {
                "rank": idx + 1,
                "start": round(start, 2),
                "end": round(end, 2),
                "duration": round(dur, 2),
                "score": 98.0 - (idx * 2.0),
                "title": c.get("title", f"Viral Moment #{idx+1}"),
                "description": c.get("description", ""),
                "hashtags": c.get("hashtags", ["#Shorts", "#Viral", "#Gaming"]),
                "thumbnail_timestamp": round(thumb_time, 2),
                "thumbnail_headline": c.get("thumbnail_headline", "WATCH THIS!"),
                "thumbnail_style": c.get("thumbnail_style", ""),
                "thumbnail_badge": c.get("thumbnail_badge", ""),
                "reason": c.get("reason", "Identified by Gemini AI as peak viral retention moment"),
                "hook": c.get("title", ""),
                "edit_plan": {
                    "speed": speed,
                    "color_grade": color_grade,
                    "zoom_punch": bool(raw_edit.get("zoom_punch", False)),
                    "hook_overlay": str(raw_edit.get("hook_overlay", "")).strip()[:45]
                }
            }
            if series_mode:
                clip_dict["series_part"] = idx + 1
            validated_clips.append(clip_dict)

        if series_mode:
            validated_clips.sort(key=lambda x: x["start"])
            for idx, c in enumerate(validated_clips):
                c["series_part"] = idx + 1
                c["rank"] = idx + 1

        return validated_clips
