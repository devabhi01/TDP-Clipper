import re
import os
import json
import logging
import numpy as np
from typing import List, Dict, Any, Optional

logger = logging.getLogger("video_engine.viral_finder")

# Categorized Viral & Retention Keywords (Multilingual: English + Hindi / Hinglish + Gaming Slang)
HOOK_TRIGGERS = {
    # Shock, exclamation, reaction, curiosity
    "omg", "no way", "wtf", "what the fuck", "holy shit", "are you serious", "are you kidding",
    "wait what", "look at that", "unbelievable", "insane", "crazy", "impossible", "busted", "wasted",
    "bruh", "bro what", "yo wtf", "screaming", "freaking out", "caught on camera", "watch this",
    "listen", "did you see", "secret", "never do this", "you won't believe", "what happened",
    # Hindi / Hinglish shock & reaction
    "bhai", "are bhai", "kya hua", "mar gaya", "teri toh", "abe saale", "bhenchod", "dekh dekh",
    "ruk ruk", "ye kya hai", "khatam", "chala gaya", "arre re", "gadbad", "fasi gaya", "bhag bhag",
    "bawaal", "dhoka", "gaya gaya", "are yaar", "abey", "oye", "dekho", "baap re", "op bhai"
}

ACTION_TRIGGERS = {
    # High stakes action, gaming intensity, stunts
    "stole", "steal", "ferrari", "supercar", "heist", "tank", "rocket", "jet", "police", "cops",
    "5 star", "wanted", "bounty", "sniper", "headshot", "clutch", "ace", "kill", "killed", "died",
    "escape", "escaped", "glitch", "hack", "fastest", "record", "money", "million", "billion",
    "rich", "speed", "drift", "jump", "ramp", "exploded", "explosion", "destroyed", "chase",
    "trap", "weapon", "myth", "busted myth", "gta", "gta6", "mission", "level", "boss",
    # Hindi / Hinglish action
    "gaadi", "police", "paisa", "loot", "maar", "goli", "bachao", "udao", "bomb", "blast",
    "hacker", "cheat code", "gaddi", "thoko", "pakad", "chor", "speed", "stunt"
}

HUMOR_FAIL_TRIGGERS = {
    # Laughs, blunders, epic fails
    "lol", "lmao", "fail", "fails", "epic fail", "funny", "choke", "choked", "noob", "bot",
    "troll", "trolled", "stupid", "idiot", "clown", "rip", "gg", "screwed", "karma", "dead",
    # Hindi / Hinglish humor
    "chutiya", "gadha", "popat", "masti", "haso", "haste", "chori", "panga", "lag gaye"
}

ALL_VIRAL_KEYWORDS = HOOK_TRIGGERS | ACTION_TRIGGERS | HUMOR_FAIL_TRIGGERS

class ViralClipFinder:
    def __init__(self, min_duration: float = 25.0, max_duration: float = 55.0):
        self.min_duration = min_duration
        self.max_duration = max_duration

    def find_viral_moments(
        self,
        duration: float,
        transcription_segments: List[Dict[str, Any]],
        times: np.ndarray,
        energy_curve: np.ndarray,
        top_k: int = 5,
        llm_api_key: Optional[str] = None,
        series_mode: bool = False
    ) -> List[Dict[str, Any]]:
        """
        Identify top viral candidates using multi-factor retention modeling:
        1. 3-Second Opening Hook Strength (Speech start + Hook Words + Reaction Volume)
        2. Audio Burst Contrast & Dynamic Climax Arc (Surprise factor, not flat noise)
        3. Speech Cadence & Conversational Pacing (Optimal 2.2 - 3.8 words/sec)
        4. Multilingual Slang & Gaming Intensity Matching (English + Hindi/Hinglish)
        5. Clean Ending Boundary (No cut mid-word or mid-sentence)
        6. Sweet-Spot Duration (30s - 45s optimal YouTube Shorts retention)
        """
        # If video is already shorter than max_duration, the whole video is the clip
        if duration <= self.max_duration:
            hook_text = transcription_segments[0]["text"] if transcription_segments else "Highlights"
            return [{
                "rank": 1,
                "start": 0.0,
                "end": round(duration, 2),
                "duration": round(duration, 2),
                "score": 95.0,
                "title": f"Viral Moment: {hook_text[:40]}...",
                "hook": hook_text[:100],
                "reason": "Complete highlight video fits in Shorts format"
            }]

        candidates = []

        # -------------------------------------------------------------
        # PATH A: Transcript-Anchored Candidate Windows
        # -------------------------------------------------------------
        if transcription_segments:
            for i, start_seg in enumerate(transcription_segments):
                start_time = max(0.0, start_seg["start"])

                for j in range(i, len(transcription_segments)):
                    end_seg = transcription_segments[j]
                    end_time = end_seg["end"]
                    cand_dur = end_time - start_time

                    if cand_dur < self.min_duration:
                        continue
                    if cand_dur > self.max_duration:
                        break

                    # 1. Audio Excitement & Dynamic Climax
                    time_mask = (times >= start_time) & (times <= end_time)
                    if np.any(time_mask):
                        clip_energies = energy_curve[time_mask]
                        avg_energy = float(np.mean(clip_energies))
                        peak_energy = float(np.max(clip_energies))
                        peak_pos = float(np.argmax(clip_energies)) / max(1, len(clip_energies))
                        # Climax bonus: peak occurs in middle-to-end of clip (narrative buildup)
                        climax_bonus = 8.0 if (0.35 <= peak_pos <= 0.85) else 2.0
                    else:
                        avg_energy = 0.5
                        peak_energy = 0.5
                        climax_bonus = 4.0

                    # 2. 3-Second Opening Hook Analysis (Critical for Swipe-Away Prevention)
                    hook_window_mask = (times >= start_time) & (times <= min(duration, start_time + 3.0))
                    opening_energy = float(np.mean(energy_curve[hook_window_mask])) if np.any(hook_window_mask) else 0.5

                    first_text = start_seg["text"].lower()
                    hook_score = 0.0

                    # Check for hook words in the opening sentence
                    hook_words_found = [k for k in HOOK_TRIGGERS if k in first_text]
                    if hook_words_found:
                        hook_score += min(18.0, 8.0 + len(hook_words_found) * 5.0)

                    # Question / Exclamation mark hook
                    if "?" in first_text:
                        hook_score += 7.0
                    if "!" in first_text:
                        hook_score += 5.0

                    # Opening volume punch
                    if opening_energy > 0.6:
                        hook_score += 5.0

                    # 3. Content Virality & Multilingual Keyword Density
                    clip_segments = transcription_segments[i:j+1]
                    total_text = " ".join(s["text"] for s in clip_segments).lower()
                    word_count = len(total_text.split())
                    speech_rate = word_count / max(1.0, cand_dur)  # words per second

                    action_matches = len([k for k in ACTION_TRIGGERS if k in total_text])
                    humor_matches = len([k for k in HUMOR_FAIL_TRIGGERS if k in total_text])
                    all_matches = len([k for k in ALL_VIRAL_KEYWORDS if k in total_text])

                    keyword_score = min(22.0, action_matches * 4.5 + humor_matches * 5.0 + all_matches * 2.0)

                    # 4. Speech Cadence / Pacing (Optimal 2.2 - 3.8 words/sec)
                    if 2.0 <= speech_rate <= 4.0:
                        cadence_score = 15.0
                    elif speech_rate > 4.0:
                        cadence_score = 10.0
                    else:
                        cadence_score = max(0.0, speech_rate * 5.0)

                    # 5. Clean Ending Bonus (ends with punctuation or natural sentence stop)
                    last_text = end_seg["text"].strip()
                    clean_end_score = 6.0 if (last_text.endswith((".", "!", "?", "...", "।"))) else 3.0

                    # 6. Optimal Duration Sweet Spot (30s - 45s has highest YouTube Shorts completion rate)
                    if 30.0 <= cand_dur <= 45.0:
                        dur_score = 10.0
                    elif 25.0 <= cand_dur <= 50.0:
                        dur_score = 7.0
                    else:
                        dur_score = 4.0

                    # Combined Virality Score (0 - 100)
                    energy_component = (avg_energy * 0.35 + peak_energy * 0.65) * 25.0
                    total_score = round(min(100.0, (
                        energy_component +
                        climax_bonus +
                        hook_score +
                        keyword_score +
                        cadence_score +
                        clean_end_score +
                        dur_score
                    )), 1)

                    candidates.append({
                        "start": round(start_time, 2),
                        "end": round(end_time, 2),
                        "duration": round(cand_dur, 2),
                        "score": total_score,
                        "title": f"Clip @ {int(start_time//60)}m{int(start_time%60):02d}s: {start_seg['text'][:35]}...",
                        "hook": start_seg["text"][:100],
                        "reason": f"Excitement {peak_energy:.2f}, hook score {hook_score:.1f}, speech {speech_rate:.1f} wps, keywords: {action_matches + humor_matches}"
                    })

        # -------------------------------------------------------------
        # PATH B: Reaction Peak Anchoring (Pure Audio / Long Stream Scan)
        # -------------------------------------------------------------
        if not candidates and len(energy_curve) > 0:
            # 1. Find prominent local excitement peaks across the energy curve
            peak_indices = []
            neighborhood = 25  # 25 seconds radius
            curve_len = len(energy_curve)

            for t_idx in range(15, curve_len - 15):
                val = energy_curve[t_idx]
                if val >= 0.30:
                    local_max = np.max(energy_curve[max(0, t_idx - neighborhood):min(curve_len, t_idx + neighborhood)])
                    if val == local_max and not any(abs(t_idx - p) < 35 for p in peak_indices):
                        peak_indices.append(t_idx)

            # Build targeted candidate windows around reaction peaks
            # (10s suspense buildup -> peak reaction -> 35s aftermath)
            for p_idx in peak_indices:
                p_time = float(times[p_idx]) if p_idx < len(times) else float(p_idx)
                cand_start = max(0.0, p_time - 12.0)
                cand_end = min(duration, cand_start + 45.0)
                cand_dur = round(cand_end - cand_start, 2)

                mask = (times >= cand_start) & (times <= cand_end)
                sub_e = energy_curve[mask] if np.any(mask) else [0.5]
                peak_val = float(np.max(sub_e))
                avg_val = float(np.mean(sub_e))

                score = round(min(100.0, peak_val * 60.0 + avg_val * 35.0 + 5.0), 1)
                start_m, start_s = int(cand_start // 60), int(cand_start % 60)

                candidates.append({
                    "start": round(cand_start, 2),
                    "end": round(cand_end, 2),
                    "duration": cand_dur,
                    "score": score,
                    "title": f"Action Peak @ {start_m}m{start_s:02d}s",
                    "hook": "Peak Reaction & Gameplay Highlight",
                    "reason": f"High energy burst (peak: {peak_val:.2f}, avg: {avg_val:.2f})"
                })

            # Also add sliding windows to catch continuous high-energy chases/fights
            step = 20.0
            clip_len = 45.0
            cur = 0.0
            while cur + clip_len <= duration:
                mask = (times >= cur) & (times <= cur + clip_len)
                sub_e = energy_curve[mask] if np.any(mask) else [0.5]
                peak_val = float(np.max(sub_e))
                avg_val = float(np.mean(sub_e))
                score = round(min(100.0, peak_val * 55.0 + avg_val * 40.0), 1)

                start_m, start_s = int(cur // 60), int(cur % 60)
                candidates.append({
                    "start": round(cur, 2),
                    "end": round(cur + clip_len, 2),
                    "duration": round(clip_len, 2),
                    "score": score,
                    "title": f"Action Sequence @ {start_m}m{start_s:02d}s",
                    "hook": "Intense gameplay action sequence",
                    "reason": f"Continuous high energy action (peak: {peak_val:.2f})"
                })
                cur += step

        # Sort all candidates by virality score descending
        candidates.sort(key=lambda x: x["score"], reverse=True)

        # -------------------------------------------------------------
        # Non-Maximum Suppression (NMS) to eliminate near-duplicate clips
        # -------------------------------------------------------------
        overlap_ratio = 0.25 if (top_k >= 10 or top_k <= 0) else 0.35
        selected = []
        for cand in candidates:
            overlaps = False
            for s in selected:
                overlap_start = max(cand["start"], s["start"])
                overlap_end = min(cand["end"], s["end"])
                if overlap_end > overlap_start:
                    overlap_dur = overlap_end - overlap_start
                    if overlap_dur > (overlap_ratio * cand["duration"]):
                        overlaps = True
                        break
            if not overlaps:
                cand["rank"] = len(selected) + 1
                selected.append(cand)
                if top_k > 0 and len(selected) >= top_k:
                    break

        # If series mode is requested, sort chronologically so Part 1, Part 2, ... tell the story
        if series_mode:
            selected.sort(key=lambda x: x["start"])
            for idx, cand in enumerate(selected):
                part_num = idx + 1
                cand["series_part"] = part_num
                cand["rank"] = part_num
                cand["title"] = f"[Part {part_num}] {cand['title']}"
                cand["thumbnail_headline"] = f"PART {part_num}: {cand.get('hook', 'WATCH THIS')[:20].upper()}"

        return selected

    def partition_full_video_series(
        self,
        duration: float,
        transcription_segments: Optional[List[Dict[str, Any]]] = None,
        target_part_duration: float = 55.0,
        min_part_duration: float = 30.0,
        max_part_duration: float = 60.0,
        series_title: Optional[str] = None,
        max_total_parts: int = 50
    ) -> List[Dict[str, Any]]:
        """
        Partition the entire video duration sequentially from 0:00 to end into continuous
        back-to-back episodic Parts (Part 1, Part 2, ... Part N) for YouTube Shorts.
        Aligns boundaries to natural speech/sentence endings whenever available.
        """
        parts = []
        cur_start = 0.0
        part_idx = 1
        base_title = (series_title or "Series").strip()

        # Build list of potential natural split points from speech segments
        speech_cut_points = []
        if transcription_segments:
            for s in transcription_segments:
                speech_cut_points.append(s["end"])

        while cur_start < duration:
            desired_end = cur_start + target_part_duration

            # If remaining tail is within max duration, include it all
            remaining = duration - cur_start
            if remaining <= max_part_duration:
                cand_end = duration
            else:
                window_min = cur_start + min_part_duration
                window_max = min(duration, cur_start + max_part_duration)

                # Find speech boundary in window
                valid_cuts = [pt for pt in speech_cut_points if window_min <= pt <= window_max]
                if valid_cuts:
                    cand_end = min(valid_cuts, key=lambda x: abs(x - desired_end))
                else:
                    cand_end = min(window_max, desired_end)

            cand_dur = round(cand_end - cur_start, 2)
            if cand_dur < 15.0 and parts:
                parts[-1]["end"] = round(cand_end, 2)
                parts[-1]["duration"] = round(parts[-1]["end"] - parts[-1]["start"], 2)
                break

            start_m = int(cur_start // 60)
            start_s = int(cur_start % 60)
            end_m = int(cand_end // 60)
            end_s = int(cand_end % 60)

            part_text = ""
            if transcription_segments:
                seg_texts = [
                    s["text"] for s in transcription_segments 
                    if s["end"] >= cur_start and s["start"] <= cand_end
                ]
                part_text = " ".join(seg_texts).strip()

            hook_snippet = part_text[:35].strip() if part_text else f"{start_m:02d}:{start_s:02d}-{end_m:02d}:{end_s:02d}"

            parts.append({
                "rank": part_idx,
                "series_part": part_idx,
                "start": round(cur_start, 2),
                "end": round(cand_end, 2),
                "duration": cand_dur,
                "score": 90.0,
                "title": f"[Part {part_idx}] {base_title}: {hook_snippet}",
                "hook": hook_snippet,
                "thumbnail_headline": f"PART {part_idx}: {base_title.upper()[:16]}",
                "reason": f"Full Video Sequential Series (Part {part_idx}) from {start_m:02d}:{start_s:02d} to {end_m:02d}:{end_s:02d}"
            })

            cur_start = cand_end
            part_idx += 1

            if max_total_parts and part_idx > max_total_parts:
                logger.warning(f"Full video series capped at {max_total_parts} parts for safety.")
                break

        return parts
