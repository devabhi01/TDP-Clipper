import os
import re
import time
import json
import queue
import datetime
import threading
import logging
from typing import Dict, Any, List, Optional, Callable
from .downloader import YouTubeDownloader, sanitize_filename
from .audio_analyzer import AudioAnalyzer
from .transcriber import Transcriber
from .viral_finder import ViralClipFinder, parse_prompt_edit_directives
from .subtitle_gen import SubtitleGenerator
from .video_processor import VideoProcessor
from .gemini_ai import GeminiViralAnalyzer
from .thumbnail_gen import ThumbnailGenerator
from .live_chat_analyzer import LiveChatAnalyzer
from .youtube_uploader import YouTubeUploader

logger = logging.getLogger("video_engine.pipeline")

class JobCancelledException(Exception):
    """Raised when video generation is stopped by the user."""
    pass

class VideoEnginePipeline:
    def __init__(
        self,
        downloads_dir: str = "downloads",
        outputs_dir: str = "outputs",
        whisper_model: str = "base"
    ):
        self.downloads_dir = downloads_dir
        self.outputs_dir = outputs_dir
        os.makedirs(downloads_dir, exist_ok=True)
        os.makedirs(outputs_dir, exist_ok=True)

        self.downloader = YouTubeDownloader(download_dir=downloads_dir)
        self.audio_analyzer = AudioAnalyzer()
        self.transcriber = Transcriber(model_size=whisper_model)
        self.viral_finder = ViralClipFinder(min_duration=25.0, max_duration=60.0)
        self.subtitle_gen = SubtitleGenerator()
        self.video_processor = VideoProcessor(output_dir=outputs_dir)
        self.thumbnail_gen = ThumbnailGenerator(output_dir=outputs_dir)
        self.live_chat_analyzer = LiveChatAnalyzer()
        self.youtube_uploader = YouTubeUploader(storage_dir=os.path.join(outputs_dir, ".youtube"))

    def process_youtube_video(
        self,
        url: str,
        num_shorts: int = 3,
        framing_mode: str = "blur_background",
        burn_captions: bool = True,
        gemini_api_key: Optional[str] = None,
        progress_cb: Optional[Callable[[float, str], None]] = None,
        video_quality: str = "1080p",
        series_mode: bool = False,
        series_title: Optional[str] = None,
        caption_position: str = "near_facecam",
        delete_source: bool = True,
        full_video_series: bool = False,
        custom_prompt: Optional[str] = None,
        live_capture_seconds: int = 300,
        live_continuous: bool = True,
        use_live_chat: bool = True,
        thumbnail_style: str = "auto",
        auto_upload: Optional[bool] = None,
        custom_facecam: Optional[Dict[str, float]] = None,
        controller: Optional[Any] = None
    ) -> Dict[str, Any]:
        """
        Full automated pipeline with optional Gemini AI and continuous parallel Live Stream chunking.
        """
        def check_cancel():
            if controller and controller.is_cancelled():
                raise JobCancelledException("Video generation stopped by user.")

        def update(pct: float, msg: str, partial_results: Optional[Dict[str, Any]] = None):
            check_cancel()
            logger.info(f"[{pct:.1f}%] {msg}")
            if progress_cb:
                try:
                    progress_cb(pct, msg, partial_results)
                except TypeError:
                    progress_cb(pct, msg)

        check_cancel()

        # Check if URL is an active LIVE broadcast OR a long VOD (>10m) for chunked parallel processing
        if live_continuous:
            try:
                peek_info = self.downloader.extract_info(url)
                is_active_live = bool(peek_info.get("is_live"))
                vod_dur = float(peek_info.get("duration") or 0)
                is_long_vod = (not is_active_live) and (vod_dur > max(600.0, float(live_capture_seconds) + 60.0)) and (not full_video_series)
                if is_active_live or is_long_vod:
                    return self._process_live_stream_continuous(
                        url=url,
                        info_dict=peek_info,
                        num_shorts=num_shorts,
                        framing_mode=framing_mode,
                        burn_captions=burn_captions,
                        gemini_api_key=gemini_api_key,
                        update_fn=update,
                        check_cancel=check_cancel,
                        video_quality=video_quality,
                        series_mode=series_mode,
                        series_title=series_title,
                        caption_position=caption_position,
                        custom_prompt=custom_prompt,
                        chunk_seconds=live_capture_seconds,
                        thumbnail_style=thumbnail_style,
                        auto_upload=auto_upload,
                        use_live_chat=use_live_chat,
                        custom_facecam=custom_facecam,
                        controller=controller
                    )
            except JobCancelledException:
                raise
            except Exception as pe:
                logger.warning(f"Chunked stream pre-check skipped ({pe}); continuing with standard pipeline.")

        # 1. Download
        update(5.0, f"Downloading YouTube video / stream in {video_quality} quality...")
        dl_res = self.downloader.download(
            url, 
            quality=video_quality, 
            progress_callback=lambda p, m: update(5.0 + (p * 0.25), m),
            cancel_check=controller.is_cancelled if controller else None,
            live_capture_seconds=live_capture_seconds,
            register_process=controller.register_process if controller else None,
            unregister_process=controller.unregister_process if controller else None
        )
        check_cancel()
        video_path = dl_res["file_path"]
        video_id = dl_res["video_id"]
        title = dl_res["title"]
        duration = dl_res["duration"]

        effective_series_title = series_title.strip() if series_title and series_title.strip() else title[:25].strip()

        # Structured, agent-ready output directory
        clean_slug = sanitize_filename(title).replace(" ", "_").lower()[:32].strip("_")
        job_dir_name = f"{video_id}_{clean_slug}"
        job_dir = os.path.join(self.outputs_dir, job_dir_name)
        
        shorts_dir = os.path.join(job_dir, "shorts")
        thumbs_dir = os.path.join(job_dir, "thumbnails")
        meta_dir = os.path.join(job_dir, "metadata")
        captions_dir = os.path.join(job_dir, "captions")

        os.makedirs(shorts_dir, exist_ok=True)
        os.makedirs(thumbs_dir, exist_ok=True)
        os.makedirs(meta_dir, exist_ok=True)
        os.makedirs(captions_dir, exist_ok=True)

        # 2. Extract audio & energy curve
        update(32.0, "Extracting audio and analyzing volume/excitement dynamics...")
        audio_wav = os.path.join(self.downloads_dir, f"{video_id}_audio.wav")
        self.audio_analyzer.extract_audio(video_path, audio_wav)
        times, energy_curve = self.audio_analyzer.analyze_energy_curve(audio_wav)

        # 2b. Optional Live Chat Replay Analysis (for completed live streams)
        chat_json_path = None
        chat_messages = []
        if use_live_chat and not dl_res.get("is_live"):
            update(36.0, "Checking YouTube Live Chat replay for hype & reaction spikes...")
            chat_json_path = self.live_chat_analyzer.fetch_live_chat(url, video_id, self.downloads_dir)
            if chat_json_path:
                chat_messages = self.live_chat_analyzer.parse_live_chat(chat_json_path, max_duration=duration)
                if chat_messages:
                    import numpy as np
                    c_times, c_curve = self.live_chat_analyzer.analyze_chat_curve(chat_messages, duration=duration)
                    c_interp = np.interp(times, c_times, c_curve)
                    energy_curve = np.clip(0.60 * energy_curve + 0.40 * c_interp, 0.0, 1.0)
                    logger.info(f"Blended {len(chat_messages)} live chat messages into excitement curve.")

        # 3 & 4. Speech Transcription & Viral Clip Detection
        gemini = GeminiViralAnalyzer(api_key=gemini_api_key)
        clips = []
        segments = []

        is_all_clips = (num_shorts is None or num_shorts <= 0 or num_shorts >= 999)
        effective_num = -1 if is_all_clips else num_shorts

        if full_video_series:
            # Full Video in Series: partition the entire video sequentially from 0:00 to end
            series_mode = True
            update(40.0, f"Partitioning entire {int(duration//60)}m video into sequential episodic Series (Part 1 to End)...")
            clips = self.viral_finder.partition_full_video_series(
                duration=duration,
                transcription_segments=None,
                series_title=effective_series_title,
                max_total_parts=50
            )

            # Transcribe audio for each sequential part for animated subtitles
            update(45.0, f"Transcribing audio for all {len(clips)} episodic series parts...")
            for c_idx, c in enumerate(clips):
                pct = 45.0 + (c_idx / max(1, len(clips))) * 20.0
                start_m = int(c["start"] // 60)
                start_s = int(c["start"] % 60)
                update(pct, f"Transcribing Part #{c_idx+1}/{len(clips)} ({start_m}m{start_s:02d}s)...")
                try:
                    c_segs = self.transcriber.transcribe_range(
                        audio_wav,
                        start_time=c["start"],
                        duration=c["duration"],
                        cancel_check=controller.is_cancelled if controller else None
                    )
                    segments.extend(c_segs)
                    clip_text = " ".join(s["text"] for s in c_segs if s.get("text")).strip()
                    if clip_text:
                        c["hook"] = clip_text[:100]
                        clean_hook = clip_text[:40].strip()
                        c["title"] = f"[Part {c['series_part']}] {effective_series_title}: {clean_hook}"
                except Exception as e:
                    logger.warning(f"Part {c_idx+1} transcription failed: {e}")

        elif duration > 600.0:
            # Long video / completed live stream: locate action peaks first via energy curve (< 1 second)
            scan_top_k = max(12, effective_num * 3) if (custom_prompt and effective_num > 0) else effective_num
            clip_label = "all possible viral moments" if is_all_clips else f"top {effective_num} viral moments"
            update(40.0, f"Scanning energy dynamics across {int(duration//60)}m stream to locate {clip_label}...")
            candidate_clips = self.viral_finder.find_viral_moments(
                duration=duration,
                transcription_segments=[],
                times=times,
                energy_curve=energy_curve,
                top_k=scan_top_k,
                series_mode=series_mode,
                custom_prompt=custom_prompt,
                chat_messages=chat_messages
            )

            # Transcribe only the selected candidate moments (ultra memory-safe & fast)
            update(45.0, f"Transcribing audio for {len(candidate_clips)} viral moments...")
            for c_idx, c in enumerate(candidate_clips):
                pct = 45.0 + (c_idx / max(1, len(candidate_clips))) * 17.0
                start_m = int(c["start"] // 60)
                start_s = int(c["start"] % 60)
                update(pct, f"Transcribing Short #{c_idx+1}/{len(candidate_clips)} ({start_m}m{start_s:02d}s)...")
                try:
                    c_segs = self.transcriber.transcribe_range(
                        audio_wav,
                        start_time=c["start"],
                        duration=c["duration"],
                        cancel_check=controller.is_cancelled if controller else None
                    )
                    segments.extend(c_segs)
                    clip_text = " ".join(s["text"] for s in c_segs if s.get("text")).strip()
                    if clip_text:
                        c["hook"] = clip_text[:100]
                        clean_hook = clip_text[:40].strip()
                        prefix = f"[Part {c['series_part']}] " if (series_mode and c.get('series_part')) else ""
                        c["title"] = f"{prefix}Moment @ {start_m}m{start_s:02d}s: {clean_hook}"
                except Exception as e:
                    logger.warning(f"Clip transcription failed: {e}")

            if gemini.is_available() and segments and not is_all_clips:
                try:
                    update(63.0, f"Refining clips with Google Gemini AI for viral titles & hashtags...")
                    gemini_clips = gemini.analyze_viral_clips(
                        video_title=title,
                        total_duration=duration,
                        transcription_segments=segments,
                        num_clips=effective_num,
                        series_mode=series_mode,
                        custom_prompt=custom_prompt
                    )
                    if gemini_clips:
                        clips = gemini_clips
                except Exception as e:
                    logger.warning(f"Gemini analysis failed: {e}")

            if not clips:
                if custom_prompt and segments:
                    clips = self.viral_finder.find_viral_moments(
                        duration=duration,
                        transcription_segments=segments,
                        times=times,
                        energy_curve=energy_curve,
                        top_k=effective_num,
                        series_mode=series_mode,
                        custom_prompt=custom_prompt,
                        chat_messages=chat_messages
                    )
                else:
                    clips = candidate_clips[:effective_num] if effective_num > 0 else candidate_clips

        else:
            # Standard video (<= 10 mins): transcribe full audio
            update(45.0, "Starting Faster-Whisper transcription...")
            def on_transcribe_progress(p: float, msg: str):
                mapped = 45.0 + (p * 0.17)
                update(mapped, msg)

            segments = self.transcriber.transcribe(
                audio_wav, 
                progress_cb=on_transcribe_progress,
                cancel_check=controller.is_cancelled if controller else None
            )

            if gemini.is_available() and not is_all_clips:
                try:
                    update(62.0, f"Analyzing transcript with Google Gemini AI for top {effective_num} viral moments...")
                    clips = gemini.analyze_viral_clips(
                        video_title=title,
                        total_duration=duration,
                        transcription_segments=segments,
                        num_clips=effective_num,
                        series_mode=series_mode,
                        custom_prompt=custom_prompt
                    )
                    logger.info(f"Gemini AI identified {len(clips)} viral clips with titles & hashtags.")
                except Exception as e:
                    logger.warning(f"Gemini AI analysis failed ({e}). Falling back to audio/speech heuristic.")

            if not clips:
                clip_label = "all possible moments" if is_all_clips else f"top {effective_num} moments"
                update(65.0, f"Locating {clip_label} via audio peaks and speech density...")
                clips = self.viral_finder.find_viral_moments(
                    duration=duration,
                    transcription_segments=segments,
                    times=times,
                    energy_curve=energy_curve,
                    top_k=effective_num,
                    series_mode=series_mode,
                    custom_prompt=custom_prompt,
                    chat_messages=chat_messages
                )
        # Enrich hashtags, descriptions & thumbnail headlines using transcript + title + prompt context
        import re as _re
        title_tokens = [
            t for t in _re.findall(r"[A-Za-z0-9]+", title)
            if len(t) >= 3 and t.lower() not in {"the", "and", "for", "with", "this", "that", "from", "part", "live", "stream", "video", "official", "full", "gameplay"}
        ]
        niche_tags = []
        combined_ctx = f"{title} {custom_prompt or ''}".lower()
        if any(k in combined_ctx for k in ["gta6", "gta 6", "gta vi", "gta"]):
            niche_tags.extend(["#GTA6", "#GTAVI"])
        if framing_mode == "podcast_split" or "podcast" in combined_ctx:
            niche_tags.extend(["#Podcast", "#PodcastClips"])
        else:
            niche_tags.append("#Gaming")
        if dl_res.get("is_live") or "live" in combined_ctx:
            niche_tags.append("#LiveStream")
        for tok in title_tokens[:4]:
            tag = "#" + tok.capitalize()
            if tag not in niche_tags:
                niche_tags.append(tag)

        yt_category_id = "22" if (framing_mode == "podcast_split" or "podcast" in combined_ctx) else "20"

        for idx, c in enumerate(clips):
            part_num = c.get("series_part", idx + 1)
            # Gather spoken text inside this clip window for authentic hooks/descriptions
            clip_speech = " ".join(
                s["text"].strip() for s in segments
                if s.get("end", 0) >= c["start"] and s.get("start", 0) <= c["end"] and s.get("text")
            ).strip()
            raw_hook = (c.get("hook") or clip_speech or c.get("title") or "Watch till the end!").strip()
            # Strip internal timestamp/debug prefixes from hooks and titles
            clean_hook = _re.sub(r"^(?:Clip|Moment|Action Peak|Action Sequence)\s*@\s*\d+m\d+s:?\s*", "", raw_hook, flags=_re.IGNORECASE).strip()
            hook_snippet = clean_hook or "Watch till the end!"

            hook_words = hook_snippet.split()
            punchy_headline = " ".join(hook_words[:4]).upper() if hook_words else "WAIT FOR IT!"
            if len(punchy_headline) > 32:
                punchy_headline = punchy_headline[:32].rsplit(" ", 1)[0]

            # Build YouTube-optimal Title (no raw timestamps, <= 100 chars, includes #Shorts)
            raw_title = _re.sub(r"^(?:Clip|Moment|Action Peak|Action Sequence)\s*@\s*\d+m\d+s:?\s*", "", c.get("title", ""), flags=_re.IGNORECASE).strip()
            if not raw_title or raw_title.lower() in {"peak reaction & gameplay highlight", "intense gameplay action sequence"}:
                raw_title = f"{hook_snippet[:58].rstrip('., ')} 😱"
            if series_mode and not raw_title.startswith("[Part"):
                raw_title = f"[Part {part_num}] {raw_title}"
            if "#shorts" not in raw_title.lower() and len(raw_title) <= 90:
                raw_title = f"{raw_title} #Shorts"
            c["title"] = raw_title[:100].strip()

            # Build clean deduplicated YouTube hashtags (3-8 focused tags per YouTube best practice)
            base_tags = ["#Shorts", "#YouTubeShorts", "#Viral"]
            if series_mode:
                base_tags = [f"#Part{part_num}", "#Series"] + base_tags
            merged_tags = []
            for t in (c.get("hashtags") or []) + base_tags + niche_tags:
                clean_t = t if t.startswith("#") else f"#{t}"
                if clean_t.lower() not in {x.lower() for x in merged_tags}:
                    merged_tags.append(clean_t)
                if len(merged_tags) >= 8:
                    break
            c["hashtags"] = merged_tags

            # Build plain YouTube Studio API tags (no '#', <= 500 chars total)
            api_tags = []
            tags_char_len = 0
            for t in merged_tags + niche_tags:
                plain = t.lstrip("#").strip()
                if plain and plain.lower() not in {x.lower() for x in api_tags}:
                    if tags_char_len + len(plain) + 1 <= 480:
                        api_tags.append(plain)
                        tags_char_len += len(plain) + 1
            c["tags"] = api_tags
            c["tags_csv"] = ", ".join(api_tags)
            c["youtube_category_id"] = yt_category_id

            if series_mode:
                c["series_part"] = part_num
                if not c.get("description"):
                    c["description"] = (
                        f"😱 \"{hook_snippet[:110]}\"\n\n"
                        f"🎬 Part {part_num} of {effective_series_title} — Subscribe for Part {part_num + 1}! 👇\n"
                        f"💬 What was your favorite moment? Comment below!\n\n"
                        f"{' '.join(c['hashtags'])}"
                    )
                if not c.get("thumbnail_headline"):
                    c["thumbnail_headline"] = punchy_headline or "INSANE MOMENT!"
            else:
                if not c.get("description"):
                    c["description"] = (
                        f"😱 \"{hook_snippet[:110]}\"\n\n"
                        f"📺 Full Video: {title[:65]}\n"
                        f"💬 Wait till the end — what would you do here? Drop a comment! 👇\n\n"
                        f"{' '.join(c['hashtags'])}"
                    )
                if not c.get("thumbnail_headline"):
                    c["thumbnail_headline"] = punchy_headline or "WAIT FOR IT!"

            # Ensure hashtags appear in description for YouTube Shorts indexing
            if c.get("description") and "#shorts" not in c["description"].lower():
                c["description"] = c["description"].rstrip() + "\n\n" + " ".join(c["hashtags"])

            if "thumbnail_timestamp" not in c:
                c["thumbnail_timestamp"] = c["start"] + ((c["end"] - c["start"]) * 0.45)

        # 5. Render Shorts & Thumbnails
        prompt_directives = parse_prompt_edit_directives(custom_prompt)
        rendered_shorts = []
        clip_weight = 30.0 / max(1, len(clips))

        for idx, clip in enumerate(clips):
            clip_idx = idx + 1
            part_num = clip.get("series_part") if series_mode else None
            update(70.0 + (idx * clip_weight), f"Rendering Short #{clip_idx}/{len(clips)}: {clip['title']}")

            prefix = "part" if series_mode else "short"
            clip_base = f"{prefix}_{clip_idx:02d}"

            # Merge AI edit_plan with explicit prompt directives
            ai_plan = clip.get("edit_plan") or {}
            clip_edit_plan = {
                "speed": prompt_directives["speed"] if prompt_directives["speed"] != 1.0 else ai_plan.get("speed", 1.0),
                "color_grade": prompt_directives["color_grade"] if prompt_directives["color_grade"] != "none" else ai_plan.get("color_grade", "none"),
                "zoom_punch": bool(prompt_directives["zoom_punch"] or ai_plan.get("zoom_punch", False)),
                "hook_overlay": prompt_directives["hook_overlay"] or ai_plan.get("hook_overlay", ""),
            }

            ass_path = None
            if burn_captions:
                ass_file = os.path.join(captions_dir, f"{clip_base}.ass")
                self.subtitle_gen.generate_ass(
                    clip_start=clip["start"],
                    clip_end=clip["end"],
                    transcription_segments=segments,
                    output_ass_path=ass_file,
                    position=caption_position,
                    speed=clip_edit_plan["speed"]
                )
                ass_path = ass_file

            output_video_file = os.path.join(shorts_dir, f"{clip_base}.mp4")
            exported_file = self.video_processor.export_short(
                video_path=video_path,
                start_time=clip["start"],
                end_time=clip["end"],
                output_filename=output_video_file,
                mode=framing_mode,
                ass_subtitles_path=ass_path,
                series_part=part_num,
                series_title=effective_series_title if series_mode else None,
                cancel_check=controller.is_cancelled if controller else None,
                register_process=controller.register_process if controller else None,
                unregister_process=controller.unregister_process if controller else None,
                edit_plan=clip_edit_plan,
                custom_facecam=custom_facecam
            )

            # Generate Thumbnail (Trend & Audience tailored)
            thumb_file = os.path.join(thumbs_dir, f"{clip_base}_thumb.jpg")
            thumb_headline = clip.get("thumbnail_headline", "WAIT FOR IT!")
            requested_style = thumbnail_style if (thumbnail_style and thumbnail_style != "auto") else (clip.get("thumbnail_style") or "auto")
            resolved_style = self.thumbnail_gen.resolve_trend_style(
                requested_style=requested_style,
                framing_mode=framing_mode,
                title=f"{title} {custom_prompt or ''}",
                is_live=bool(dl_res.get("is_live"))
            )
            thumb_badge = (
                f"PART {part_num or clip_idx}" if series_mode
                else (clip.get("thumbnail_badge") or ("PODCAST CLIP" if framing_mode == "podcast_split" else ("LIVE CLIP" if dl_res.get("is_live") else "VIRAL CLIP")))
            )
            thumb_time = clip.get("thumbnail_timestamp", clip["start"] + 3.0)

            try:
                thumb_path = self.thumbnail_gen.generate_short_thumbnail(
                    video_path=exported_file,
                    timestamp=max(0.5, thumb_time - clip["start"]),
                    headline=thumb_headline,
                    output_filename=thumb_file,
                    badge_text=thumb_badge,
                    style=resolved_style
                )
            except Exception as e:
                logger.warning(f"Thumbnail generation failed: {e}")
                thumb_path = None

            # Save metadata json for creators and agents
            meta_file = os.path.join(meta_dir, f"{clip_base}_meta.json")
            meta_data = {
                "short_id": clip_idx,
                "title": clip["title"],
                "series_part": part_num,
                "series_title": effective_series_title if series_mode else None,
                "description": clip.get("description", ""),
                "hashtags": clip.get("hashtags", []),
                "hashtags_str": " ".join(clip.get("hashtags", [])),
                "tags": clip.get("tags", []),
                "tags_csv": clip.get("tags_csv", ""),
                "youtube_category_id": clip.get("youtube_category_id", "20"),
                "duration": clip["duration"],
                "start": clip["start"],
                "end": clip["end"],
                "score": clip["score"],
                "reason": clip.get("reason", ""),
                "video_file": f"shorts/{clip_base}.mp4",
                "video_url": f"/outputs/{job_dir_name}/shorts/{clip_base}.mp4",
                "thumbnail_file": f"thumbnails/{clip_base}_thumb.jpg" if thumb_path else None,
                "thumbnail_url": f"/outputs/{job_dir_name}/thumbnails/{clip_base}_thumb.jpg" if thumb_path else None,
                "absolute_video_path": os.path.abspath(exported_file),
                "absolute_thumbnail_path": os.path.abspath(thumb_path) if thumb_path else None
            }

            with open(meta_file, "w", encoding="utf-8") as mf:
                json.dump(meta_data, mf, indent=2, ensure_ascii=False)

            rendered_shorts.append({
                "short_id": clip_idx,
                "series_part": part_num,
                "title": clip["title"],
                "description": meta_data["description"],
                "hashtags": meta_data["hashtags"],
                "hashtags_str": meta_data["hashtags_str"],
                "tags": meta_data["tags"],
                "tags_csv": meta_data["tags_csv"],
                "youtube_category_id": meta_data["youtube_category_id"],
                "start": clip["start"],
                "end": clip["end"],
                "duration": clip["duration"],
                "score": clip["score"],
                "reason": clip["reason"],
                "file_path": exported_file,
                "filename": f"{job_dir_name}/shorts/{clip_base}.mp4",
                "video_url": meta_data["video_url"],
                "thumbnail_url": meta_data["thumbnail_url"],
                "thumbnail_file": meta_data["thumbnail_file"],
                "absolute_thumbnail_path": meta_data["absolute_thumbnail_path"],
                "metadata_file": f"metadata/{clip_base}_meta.json",
                "absolute_metadata_path": os.path.abspath(meta_file)
            })

        # 5b. Optional Automated YouTube Upload
        import datetime
        yt_settings = self.youtube_uploader.get_settings()
        should_auto_upload = yt_settings.get("auto_upload", False) if auto_upload is None else bool(auto_upload)
        if should_auto_upload:
            if not self.youtube_uploader.is_connected():
                logger.warning("YouTube Auto-Upload enabled, but no YouTube channel is connected. Skipping upload.")
            else:
                sched_enabled = bool(yt_settings.get("schedule_enabled", False))
                sched_hours = int(yt_settings.get("schedule_interval_hours", 4))
                for u_idx, s in enumerate(rendered_shorts):
                    check_cancel()
                    update(94.0 + (u_idx / max(1, len(rendered_shorts))) * 4.0, f"Uploading Short #{u_idx+1}/{len(rendered_shorts)} to YouTube...")
                    publish_at = None
                    if sched_enabled:
                        publish_at = self.youtube_uploader.compute_publish_at(
                            index=u_idx,
                            start_at_utc=yt_settings.get("schedule_start_at"),
                            interval_hours=sched_hours
                        )
                    try:
                        up_res = self.youtube_uploader.upload_short(
                            video_path=s["file_path"],
                            title=s["title"],
                            description=s["description"],
                            tags=s.get("tags", []),
                            category_id=s.get("youtube_category_id", "20"),
                            publish_at=publish_at,
                            thumbnail_path=s.get("absolute_thumbnail_path")
                        )
                        s["youtube_video_id"] = up_res["video_id"]
                        s["youtube_url"] = up_res["shorts_url"]
                        s["youtube_privacy"] = up_res["privacy_status"]
                        s["youtube_publish_at"] = publish_at
                    except Exception as ue:
                        logger.error(f"Auto-upload failed for Short #{u_idx+1}: {ue}")
                        s["youtube_upload_error"] = str(ue)

        # Save Master Agent Manifest JSON
        manifest_data = {
            "agent_ready": True,
            "video_id": video_id,
            "source_title": title,
            "series_mode": series_mode,
            "series_title": effective_series_title if series_mode else None,
            "total_shorts": len(rendered_shorts),
            "output_directory": os.path.abspath(job_dir),
            "relative_directory": job_dir_name,
            "created_at": datetime.datetime.utcnow().isoformat() + "Z",
            "shorts": rendered_shorts
        }
        manifest_path = os.path.join(job_dir, "manifest.json")
        with open(manifest_path, "w", encoding="utf-8") as mf:
            json.dump(manifest_data, mf, indent=2, ensure_ascii=False)

        # 6. Delete downloaded source video and audio to free up disk space
        if delete_source:
            update(98.0, "Cleaning up large downloaded video & audio files to free disk space...")
            try:
                if os.path.exists(video_path):
                    os.remove(video_path)
                    logger.info(f"Deleted downloaded source video to save disk space: {video_path}")
                if os.path.exists(audio_wav):
                    os.remove(audio_wav)
                    logger.info(f"Deleted extracted audio wav: {audio_wav}")
                if chat_json_path and os.path.exists(chat_json_path):
                    os.remove(chat_json_path)
                    logger.info(f"Deleted live chat replay json: {chat_json_path}")
            except Exception as e:
                logger.warning(f"Cleanup error (non-fatal): {e}")

        update(100.0, f"Successfully created {len(rendered_shorts)} viral Shorts in {job_dir_name}/ with agent manifest.json!")

        return {
            "video_id": video_id,
            "title": title,
            "duration": duration,
            "output_folder": job_dir_name,
            "manifest_file": os.path.abspath(manifest_path),
            "shorts": rendered_shorts
        }

    def _process_live_stream_continuous(
        self,
        url: str,
        info_dict: Dict[str, Any],
        num_shorts: int,
        framing_mode: str,
        burn_captions: bool,
        gemini_api_key: Optional[str],
        update_fn: Callable[..., None],
        check_cancel: Callable[[], None],
        video_quality: str,
        series_mode: bool,
        series_title: Optional[str],
        caption_position: str,
        custom_prompt: Optional[str],
        chunk_seconds: int,
        thumbnail_style: str,
        auto_upload: Optional[bool],
        use_live_chat: bool = True,
        custom_facecam: Optional[Dict[str, float]] = None,
        controller: Optional[Any] = None
    ) -> Dict[str, Any]:
        """
        Continuous Producer-Consumer Pipeline for both active LIVE streams and long VODs (>10m):
        - Producer thread downloads in 5-10 min chunks until stream/VOD ends or user stops.
        - Consumer (main thread) extracts clips in parallel as each chunk completes,
          streams partial results to the UI, optionally uploads to YouTube,
          and immediately deletes each chunk's raw video & audio files (whether clips were found or not).
        """
        video_id = info_dict["id"]
        title = info_dict["title"]
        is_active_live = bool(info_dict.get("is_live"))
        vod_total_duration = float(info_dict.get("duration") or 0.0)
        mode_tag = "🔴 LIVE" if is_active_live else "📦 LONG VOD"
        effective_series_title = series_title.strip() if series_title and series_title.strip() else title[:25].strip()

        clean_slug = sanitize_filename(title).replace(" ", "_").lower()[:32].strip("_")
        job_dir_name = f"{video_id}_{clean_slug}"
        job_dir = os.path.join(self.outputs_dir, job_dir_name)
        shorts_dir = os.path.join(job_dir, "shorts")
        thumbs_dir = os.path.join(job_dir, "thumbnails")
        meta_dir = os.path.join(job_dir, "metadata")
        captions_dir = os.path.join(job_dir, "captions")
        for d in (shorts_dir, thumbs_dir, meta_dir, captions_dir):
            os.makedirs(d, exist_ok=True)

        # For completed long VODs, optionally fetch live chat replay once upfront
        chat_json_path = None
        all_chat_messages: List[Dict[str, Any]] = []
        if (not is_active_live) and use_live_chat:
            update_fn(4.0, "Checking YouTube Live Chat replay for hype spikes...")
            chat_json_path = self.live_chat_analyzer.fetch_live_chat(url, video_id, self.downloads_dir)
            if chat_json_path:
                all_chat_messages = self.live_chat_analyzer.parse_live_chat(chat_json_path, max_duration=vod_total_duration or None)

        chunk_queue: queue.Queue = queue.Queue(maxsize=2)
        state_lock = threading.Lock()
        live_status = {"recording_chunk": 1, "total_duration": 0.0, "stream_ended": False}
        rendered_shorts: List[Dict[str, Any]] = []
        manifest_path = os.path.join(job_dir, "manifest.json")

        def _producer():
            chunk_idx = 1
            cur_info = info_dict
            vod_offset = 0.0
            try:
                while not (controller and controller.is_cancelled()):
                    if is_active_live:
                        if chunk_idx > 1:
                            try:
                                cur_info = self.downloader.extract_info(url)
                            except Exception as ie:
                                logger.warning(f"Live stream status check failed on chunk #{chunk_idx}: {ie}")
                                break
                            if not cur_info.get("is_live"):
                                logger.info("YouTube Live stream has ended. Stopping chunk producer.")
                                break
                    else:
                        if vod_offset >= vod_total_duration - 15.0:
                            logger.info("Reached end of long VOD. Stopping chunk producer.")
                            break

                    with state_lock:
                        live_status["recording_chunk"] = chunk_idx

                    try:
                        if is_active_live:
                            chunk_res = self.downloader.capture_live_chunk(
                                url=url,
                                info_dict=cur_info,
                                quality=video_quality,
                                chunk_seconds=chunk_seconds,
                                chunk_idx=chunk_idx,
                                cancel_check=controller.is_cancelled if controller else None,
                                register_process=controller.register_process if controller else None,
                                unregister_process=controller.unregister_process if controller else None
                            )
                        else:
                            slice_dur = min(int(chunk_seconds), int(vod_total_duration - vod_offset))
                            chunk_res = self.downloader.download_vod_chunk(
                                url=url,
                                info_dict=cur_info,
                                start_sec=vod_offset,
                                chunk_seconds=slice_dur,
                                quality=video_quality,
                                chunk_idx=chunk_idx,
                                cancel_check=controller.is_cancelled if controller else None,
                                register_process=controller.register_process if controller else None,
                                unregister_process=controller.unregister_process if controller else None
                            )
                    except InterruptedError:
                        break
                    except Exception as ce:
                        logger.warning(f"Chunk #{chunk_idx} capture ended/failed: {ce}")
                        break

                    if chunk_res.get("duration", 0) >= 20.0:
                        chunk_queue.put({"chunk_idx": chunk_idx, "start_offset": vod_offset, **chunk_res})
                    else:
                        if os.path.exists(chunk_res.get("file_path", "")):
                            try:
                                os.remove(chunk_res["file_path"])
                            except Exception:
                                pass
                        break

                    vod_offset += float(chunk_seconds)
                    chunk_idx += 1
            finally:
                with state_lock:
                    live_status["stream_ended"] = True
                chunk_queue.put(None)

        producer_thread = threading.Thread(target=_producer, daemon=True)
        producer_thread.start()

        update_fn(10.0, f"{mode_tag} started! Downloading Chunk #1 ({chunk_seconds // 60}m)...")

        gemini = GeminiViralAnalyzer(api_key=gemini_api_key)
        prompt_directives = parse_prompt_edit_directives(custom_prompt)
        yt_settings = self.youtube_uploader.get_settings()
        should_auto_upload = yt_settings.get("auto_upload", False) if auto_upload is None else bool(auto_upload)
        sched_enabled = bool(yt_settings.get("schedule_enabled", False))
        sched_hours = int(yt_settings.get("schedule_interval_hours", 4))

        per_chunk_max = 3 if (num_shorts is None or num_shorts <= 0 or num_shorts >= 999) else max(1, min(3, num_shorts))
        global_short_idx = 0

        try:
            while True:
                check_cancel()
                try:
                    item = chunk_queue.get(timeout=1.0)
                except queue.Empty:
                    with state_lock:
                        rec_c = live_status["recording_chunk"]
                    update_fn(
                        min(92.0, 15.0 + len(rendered_shorts) * 5.0),
                        f"🔴 LIVE Recording Chunk #{rec_c} ({chunk_seconds // 60}m) • {len(rendered_shorts)} Short(s) ready..."
                    )
                    continue

                if item is None:
                    break

                c_idx = item["chunk_idx"]
                c_video = item["file_path"]
                c_dur = float(item["duration"])
                c_offset = float(item.get("start_offset", 0.0))
                c_wav = os.path.join(self.downloads_dir, f"{video_id}_live_c{c_idx:03d}.wav")

                with state_lock:
                    live_status["total_duration"] += c_dur
                    rec_c = live_status["recording_chunk"]

                try:
                    update_fn(
                        min(92.0, 20.0 + len(rendered_shorts) * 4.0),
                        f"{mode_tag} Analyzing Chunk #{c_idx} while Chunk #{max(c_idx + 1, rec_c)} downloads • {len(rendered_shorts)} Short(s) ready"
                    )
                    self.audio_analyzer.extract_audio(c_video, c_wav)
                    times, energy_curve = self.audio_analyzer.analyze_energy_curve(c_wav)

                    # Time-shift live chat replay slice for this VOD chunk if available
                    chunk_chat = []
                    if all_chat_messages:
                        import numpy as np
                        chunk_chat = [
                            {**m, "time": round(m["time"] - c_offset, 2)}
                            for m in all_chat_messages
                            if c_offset <= m["time"] <= (c_offset + c_dur)
                        ]
                        if chunk_chat:
                            c_times, c_curve = self.live_chat_analyzer.analyze_chat_curve(chunk_chat, duration=c_dur)
                            c_interp = np.interp(times, c_times, c_curve)
                            energy_curve = np.clip(0.60 * energy_curve + 0.40 * c_interp, 0.0, 1.0)

                    segments = self.transcriber.transcribe(
                        c_wav,
                        cancel_check=controller.is_cancelled if controller else None
                    )

                    chunk_clips: List[Dict[str, Any]] = []
                    if gemini.is_available():
                        try:
                            chunk_clips = gemini.analyze_viral_clips(
                                video_title=title,
                                total_duration=c_dur,
                                transcription_segments=segments,
                                num_clips=per_chunk_max,
                                series_mode=series_mode,
                                custom_prompt=custom_prompt
                            )
                        except Exception as ge:
                            logger.warning(f"Gemini chunk #{c_idx} analysis failed ({ge}); using heuristic.")

                    if not chunk_clips:
                        raw_cands = self.viral_finder.find_viral_moments(
                            duration=c_dur,
                            transcription_segments=segments,
                            times=times,
                            energy_curve=energy_curve,
                            top_k=per_chunk_max,
                            series_mode=series_mode,
                            custom_prompt=custom_prompt,
                            chat_messages=chunk_chat
                        )
                        # Filter out low-excitement chunks when no viral moment occurred
                        if custom_prompt:
                            chunk_clips = [c for c in raw_cands if ("Prompt match" in c.get("reason", "") or c.get("score", 0) >= 60.0)]
                        else:
                            chunk_clips = [c for c in raw_cands if c.get("score", 0) >= 42.0]

                    if not chunk_clips:
                        logger.info(f"Live Chunk #{c_idx}: No viral moments found. Deleting chunk and moving to next.")
                        update_fn(
                            min(92.0, 20.0 + len(rendered_shorts) * 4.0),
                            f"🔴 Chunk #{c_idx}: No viral moments found (cleaned up) • Waiting for Chunk #{c_idx + 1}..."
                        )
                        continue

                    # Enrich and render found clips from this chunk
                    for local_i, clip in enumerate(chunk_clips):
                        check_cancel()
                        global_short_idx += 1
                        part_num = global_short_idx if series_mode else None
                        prefix = "part" if series_mode else "short"
                        clip_base = f"{prefix}_{global_short_idx:02d}_c{c_idx:02d}"

                        clip_speech = " ".join(
                            s["text"].strip() for s in segments
                            if s.get("end", 0) >= clip["start"] and s.get("start", 0) <= clip["end"] and s.get("text")
                        ).strip()
                        raw_hook = (clip.get("hook") or clip_speech or clip.get("title") or "Live Stream Highlight!").strip()
                        clean_hook = re.sub(r"^(?:Clip|Moment|Action Peak|Action Sequence)\s*@\s*\d+m\d+s:?\s*", "", raw_hook, flags=re.IGNORECASE).strip() or "Live Stream Highlight!"
                        raw_title = re.sub(r"^(?:Clip|Moment|Action Peak|Action Sequence)\s*@\s*\d+m\d+s:?\s*", "", clip.get("title", ""), flags=re.IGNORECASE).strip()
                        if not raw_title:
                            raw_title = f"{clean_hook[:58].rstrip('., ')} 🔴"
                        if series_mode and not raw_title.startswith("[Part"):
                            raw_title = f"[Part {part_num}] {raw_title}"
                        if "#shorts" not in raw_title.lower() and len(raw_title) <= 90:
                            raw_title = f"{raw_title} #Shorts"
                        clip["title"] = raw_title[:100].strip()

                        hashtags = clip.get("hashtags") or ["#Shorts", "#YouTubeShorts", "#LiveStream", "#Viral", "#Gaming"]
                        hashtags = [h if h.startswith("#") else f"#{h}" for h in hashtags][:8]
                        tags = [h.lstrip("#") for h in hashtags]
                        tags_csv = ", ".join(tags)
                        yt_cat = "22" if framing_mode == "podcast_split" else "20"
                        desc = clip.get("description") or (
                            f"🔴 \"{clean_hook[:110]}\"\n\n"
                            f"📺 Live Highlight from: {title[:65]}\n"
                            f"💬 Drop a comment below! 👇\n\n{' '.join(hashtags)}"
                        )

                        ai_plan = clip.get("edit_plan") or {}
                        clip_edit_plan = {
                            "speed": prompt_directives["speed"] if prompt_directives["speed"] != 1.0 else ai_plan.get("speed", 1.0),
                            "color_grade": prompt_directives["color_grade"] if prompt_directives["color_grade"] != "none" else ai_plan.get("color_grade", "none"),
                            "zoom_punch": bool(prompt_directives["zoom_punch"] or ai_plan.get("zoom_punch", False)),
                            "hook_overlay": prompt_directives["hook_overlay"] or ai_plan.get("hook_overlay", ""),
                        }

                        ass_path = None
                        if burn_captions:
                            ass_file = os.path.join(captions_dir, f"{clip_base}.ass")
                            self.subtitle_gen.generate_ass(
                                clip_start=clip["start"],
                                clip_end=clip["end"],
                                transcription_segments=segments,
                                output_ass_path=ass_file,
                                position=caption_position,
                                speed=clip_edit_plan["speed"]
                            )
                            ass_path = ass_file

                        out_mp4 = os.path.join(shorts_dir, f"{clip_base}.mp4")
                        exported_file = self.video_processor.export_short(
                            video_path=c_video,
                            start_time=clip["start"],
                            end_time=clip["end"],
                            output_filename=out_mp4,
                            mode=framing_mode,
                            ass_subtitles_path=ass_path,
                            series_part=part_num,
                            series_title=effective_series_title if series_mode else None,
                            cancel_check=controller.is_cancelled if controller else None,
                            register_process=controller.register_process if controller else None,
                            unregister_process=controller.unregister_process if controller else None,
                            edit_plan=clip_edit_plan,
                            custom_facecam=custom_facecam
                        )

                        thumb_file = os.path.join(thumbs_dir, f"{clip_base}_thumb.jpg")
                        hook_words = clean_hook.split()
                        thumb_headline = clip.get("thumbnail_headline") or (" ".join(hook_words[:4]).upper() if hook_words else "LIVE MOMENT!")
                        resolved_style = self.thumbnail_gen.resolve_trend_style(
                            requested_style=thumbnail_style if thumbnail_style != "auto" else (clip.get("thumbnail_style") or "auto"),
                            framing_mode=framing_mode,
                            title=f"{title} {custom_prompt or ''}",
                            is_live=True
                        )
                        thumb_badge = f"PART {part_num}" if series_mode else (clip.get("thumbnail_badge") or "LIVE CLIP")
                        thumb_time = clip.get("thumbnail_timestamp", clip["start"] + (clip["end"] - clip["start"]) * 0.45)
                        try:
                            thumb_path = self.thumbnail_gen.generate_short_thumbnail(
                                video_path=exported_file,
                                timestamp=max(0.5, thumb_time - clip["start"]),
                                headline=thumb_headline,
                                output_filename=thumb_file,
                                badge_text=thumb_badge,
                                style=resolved_style
                            )
                        except Exception as te:
                            logger.warning(f"Live thumbnail failed: {te}")
                            thumb_path = None

                        short_entry = {
                            "short_id": global_short_idx,
                            "live_chunk": c_idx,
                            "series_part": part_num,
                            "title": clip["title"],
                            "description": desc,
                            "hashtags": hashtags,
                            "hashtags_str": " ".join(hashtags),
                            "tags": tags,
                            "tags_csv": tags_csv,
                            "youtube_category_id": yt_cat,
                            "start": clip["start"],
                            "end": clip["end"],
                            "duration": clip["duration"],
                            "score": clip["score"],
                            "reason": clip.get("reason", ""),
                            "file_path": exported_file,
                            "filename": f"{job_dir_name}/shorts/{clip_base}.mp4",
                            "video_url": f"/outputs/{job_dir_name}/shorts/{clip_base}.mp4",
                            "thumbnail_url": f"/outputs/{job_dir_name}/thumbnails/{clip_base}_thumb.jpg" if thumb_path else None,
                            "thumbnail_file": f"thumbnails/{clip_base}_thumb.jpg" if thumb_path else None,
                            "absolute_video_path": os.path.abspath(exported_file),
                            "absolute_thumbnail_path": os.path.abspath(thumb_path) if thumb_path else None,
                            "metadata_file": f"metadata/{clip_base}_meta.json",
                            "absolute_metadata_path": os.path.abspath(os.path.join(meta_dir, f"{clip_base}_meta.json")),
                        }

                        if should_auto_upload and self.youtube_uploader.is_connected():
                            publish_at = None
                            if sched_enabled:
                                publish_at = self.youtube_uploader.compute_publish_at(
                                    index=global_short_idx - 1,
                                    start_at_utc=yt_settings.get("schedule_start_at"),
                                    interval_hours=sched_hours
                                )
                            try:
                                up_res = self.youtube_uploader.upload_short(
                                    video_path=exported_file,
                                    title=short_entry["title"],
                                    description=desc,
                                    tags=tags,
                                    category_id=yt_cat,
                                    publish_at=publish_at,
                                    thumbnail_path=short_entry["absolute_thumbnail_path"]
                                )
                                short_entry["youtube_video_id"] = up_res["video_id"]
                                short_entry["youtube_url"] = up_res["shorts_url"]
                                short_entry["youtube_privacy"] = up_res["privacy_status"]
                                short_entry["youtube_publish_at"] = publish_at
                            except Exception as ue:
                                logger.error(f"Live Short auto-upload failed: {ue}")
                                short_entry["youtube_upload_error"] = str(ue)

                        with open(short_entry["absolute_metadata_path"], "w", encoding="utf-8") as mf:
                            json.dump(short_entry, mf, indent=2, ensure_ascii=False)

                        rendered_shorts.append(short_entry)

                        # Persist manifest and stream partial results live to UI!
                        partial_payload = {
                            "agent_ready": True,
                            "video_id": video_id,
                            "title": title,
                            "source_title": title,
                            "is_live": True,
                            "duration": round(live_status["total_duration"], 2),
                            "output_folder": job_dir_name,
                            "manifest_file": os.path.abspath(manifest_path),
                            "total_shorts": len(rendered_shorts),
                            "shorts": rendered_shorts,
                        }
                        with open(manifest_path, "w", encoding="utf-8") as mf:
                            json.dump(partial_payload, mf, indent=2, ensure_ascii=False)

                        update_fn(
                            min(95.0, 25.0 + len(rendered_shorts) * 5.0),
                            f"🔴 LIVE Chunk #{c_idx}: Created Short #{global_short_idx} ({clip['title'][:32]}) • Recording next chunk...",
                            partial_results=partial_payload
                        )
                finally:
                    # Always delete chunk video & audio after processing (whether clips were made or not)
                    for tmp_f in (c_video, c_wav):
                        if tmp_f and os.path.exists(tmp_f):
                            try:
                                os.remove(tmp_f)
                                logger.info(f"Deleted processed live chunk file: {tmp_f}")
                            except Exception as de:
                                logger.warning(f"Failed to delete chunk file {tmp_f}: {de}")
        finally:
            if chat_json_path and os.path.exists(chat_json_path):
                try:
                    os.remove(chat_json_path)
                except Exception:
                    pass
            producer_thread.join(timeout=5)

        final_payload = {
            "video_id": video_id,
            "title": title,
            "duration": round(live_status["total_duration"], 2),
            "output_folder": job_dir_name,
            "manifest_file": os.path.abspath(manifest_path),
            "shorts": rendered_shorts,
        }
        update_fn(100.0, f"🔴 LIVE Stream finished! Created {len(rendered_shorts)} Short(s) in {job_dir_name}/.")
        return final_payload
