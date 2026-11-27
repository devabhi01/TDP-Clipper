import os
import json
import logging
import numpy as np
import yt_dlp
from typing import List, Dict, Any, Optional, Tuple

logger = logging.getLogger("video_engine.live_chat")

CHAT_HYPE_TOKENS = {
    "lol", "lmao", "rofl", "omg", "wtf", "no way", "clip", "clip it", "clipped",
    "clutch", "gg", "w", "www", "op", "insane", "crazy", "rip", "f", "pog",
    "bhai", "op bhai", "kya", "mar gaya", "bawaal", "popat", "haso",
    "😂", "💀", "🔥", "😱", "🤣", "😭", "🤯"
}


class LiveChatAnalyzer:
    """
    Fetches and analyzes YouTube Live Chat replay data via yt-dlp
    to detect chat velocity bursts, hype reactions, and prompt-matching viewer messages.
    """

    def fetch_live_chat(self, url: str, video_id: str, output_dir: str) -> Optional[str]:
        """
        Attempt to download YouTube live_chat JSON without downloading the video.
        Returns the path to the .live_chat.json file if available, else None.
        """
        os.makedirs(output_dir, exist_ok=True)
        expected_prefix = f"{video_id}_chat"

        # Check if already downloaded
        for f in os.listdir(output_dir):
            if f.startswith(expected_prefix) and f.endswith(".live_chat.json"):
                existing = os.path.join(output_dir, f)
                if os.path.getsize(existing) > 0:
                    logger.info(f"Using cached live chat file: {existing}")
                    return existing

        out_tmpl = os.path.join(output_dir, f"{expected_prefix}.%(ext)s")
        ydl_opts = {
            "skip_download": True,
            "writesubtitles": True,
            "subtitleslangs": ["live_chat"],
            "outtmpl": out_tmpl,
            "quiet": True,
            "no_warnings": True,
            "ignoreerrors": True,
        }

        try:
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                ydl.download([url])
        except Exception as e:
            logger.warning(f"Live chat download skipped/unavailable ({e})")
            return None

        for f in os.listdir(output_dir):
            if f.startswith(expected_prefix) and f.endswith(".live_chat.json"):
                path = os.path.join(output_dir, f)
                if os.path.getsize(path) > 0:
                    logger.info(f"Downloaded live chat replay: {path}")
                    return path

        logger.info("No live chat replay available for this video.")
        return None

    def _extract_runs_text(self, message_obj: Dict[str, Any]) -> str:
        runs = message_obj.get("runs") or []
        parts = []
        for r in runs:
            if "text" in r:
                parts.append(r["text"])
            elif "emoji" in r:
                emoji = r["emoji"]
                shortcuts = emoji.get("shortcuts") or []
                if shortcuts:
                    parts.append(shortcuts[0])
                elif emoji.get("emojiId"):
                    parts.append(emoji["emojiId"])
        return "".join(parts).strip()

    def parse_live_chat(
        self,
        chat_json_path: str,
        max_duration: Optional[float] = None
    ) -> List[Dict[str, Any]]:
        """
        Stream-parse yt-dlp .live_chat.json (NDJSON) into timestamped chat events.
        """
        messages: List[Dict[str, Any]] = []
        if not chat_json_path or not os.path.exists(chat_json_path):
            return messages

        with open(chat_json_path, "r", encoding="utf-8", errors="ignore") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    obj = json.loads(line)
                except json.JSONDecodeError:
                    continue

                replay = obj.get("replayChatItemAction")
                if not replay:
                    continue

                offset_ms_raw = replay.get("videoOffsetTimeMsec")
                if offset_ms_raw is None:
                    continue
                try:
                    offset_sec = float(offset_ms_raw) / 1000.0
                except (TypeError, ValueError):
                    continue

                if offset_sec < 0:
                    continue
                if max_duration is not None and offset_sec > max_duration:
                    continue

                for action in replay.get("actions", []):
                    add_item = action.get("addChatItemAction", {})
                    item = add_item.get("item", {})

                    renderer = item.get("liveChatTextMessageRenderer")
                    is_superchat = False
                    if not renderer:
                        renderer = item.get("liveChatPaidMessageRenderer")
                        is_superchat = bool(renderer)
                    if not renderer:
                        continue

                    text = self._extract_runs_text(renderer.get("message", {}))
                    if text or is_superchat:
                        messages.append({
                            "time": round(offset_sec, 2),
                            "text": text,
                            "is_superchat": is_superchat
                        })

        messages.sort(key=lambda m: m["time"])
        logger.info(f"Parsed {len(messages)} live chat messages from replay.")
        return messages

    def analyze_chat_curve(
        self,
        messages: List[Dict[str, Any]],
        duration: float,
        window_sec: float = 1.0
    ) -> Tuple[np.ndarray, np.ndarray]:
        """
        Convert timestamped chat messages into a normalized [0.0, 1.0] chat excitement curve
        using message velocity + hype token weighting + dynamic contrast burst.
        """
        num_bins = max(1, int(np.ceil(duration / window_sec)))
        times = (np.arange(num_bins, dtype=np.float32) + 0.5) * window_sec

        if not messages:
            return times, np.zeros(num_bins, dtype=np.float32)

        raw_scores = np.zeros(num_bins, dtype=np.float32)
        for m in messages:
            idx = int(m["time"] / window_sec)
            if 0 <= idx < num_bins:
                weight = 1.0
                lower = m["text"].lower()
                if m.get("is_superchat"):
                    weight += 2.0
                if any(tok in lower for tok in CHAT_HYPE_TOKENS):
                    weight += 1.0
                raw_scores[idx] += weight

        # Smooth slightly over 5 seconds to capture chat reaction waves (chat lags 2-4s behind action)
        smooth_k = min(5, num_bins if num_bins % 2 != 0 else max(1, num_bins - 1))
        if smooth_k >= 3:
            smoothed = np.convolve(raw_scores, np.ones(smooth_k, dtype=np.float32) / smooth_k, mode="same")
        else:
            smoothed = raw_scores

        p95 = np.percentile(smoothed, 95)
        if p95 > 0:
            norm = np.clip(smoothed / p95, 0.0, 1.0)
        else:
            norm = np.zeros_like(smoothed)

        # Dynamic burst contrast over 60s baseline
        if len(norm) > 40:
            k_size = min(61, len(norm) if len(norm) % 2 != 0 else len(norm) - 1)
            baseline = np.convolve(norm, np.ones(k_size, dtype=np.float32) / float(k_size), mode="same")
            burst = np.clip(norm - baseline, 0.0, 1.0)
            excitement = np.clip(0.35 * norm + 0.65 * (burst * 2.2), 0.0, 1.0)
        else:
            excitement = norm

        return times, excitement.astype(np.float32)
