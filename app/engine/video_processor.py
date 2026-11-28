import os
import time
import threading
import subprocess
import logging
from collections import deque
from typing import Optional, Callable, Any, Dict, List
from .face_detector import FacecamDetector

logger = logging.getLogger("video_engine.video_processor")

class VideoProcessor:
    def __init__(self, output_dir: str = "outputs"):
        self.output_dir = output_dir
        os.makedirs(self.output_dir, exist_ok=True)
        self.face_detector = FacecamDetector()

    def _has_audio_stream(self, video_path: str) -> bool:
        """Check whether the source video contains at least one audio stream."""
        try:
            res = subprocess.run(
                [
                    "ffprobe", "-v", "error",
                    "-select_streams", "a:0",
                    "-show_entries", "stream=codec_type",
                    "-of", "csv=p=0",
                    video_path
                ],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                timeout=10
            )
            return bool(res.stdout.strip())
        except Exception:
            return True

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
        unregister_process: Optional[Callable[[Any], None]] = None,
        edit_plan: Optional[Dict[str, Any]] = None,
        custom_facecam: Optional[Dict[str, float]] = None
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

        # Auto-detect facecam mode (or explicit custom snapshot / corner fallback)
        if mode in ["auto_split_facecam", "facecam_top_left", "facecam_top_right", "facecam_bottom_left", "facecam_bottom_right"]:
            face_info = {"detected": False}
            if custom_facecam and all(k in custom_facecam for k in ("x", "y", "w", "h")):
                try:
                    import cv2
                    cap = cv2.VideoCapture(video_path)
                    vid_w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)) if cap.isOpened() else 0
                    vid_h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT)) if cap.isOpened() else 0
                    cap.release()
                    if vid_w > 0 and vid_h > 0 and float(custom_facecam["w"]) > 0.02 and float(custom_facecam["h"]) > 0.02:
                        fc_w = max(64, int(float(custom_facecam["w"]) * vid_w) & ~1)
                        fc_h = max(64, int(float(custom_facecam["h"]) * vid_h) & ~1)
                        fc_w = min(vid_w & ~1, fc_w)
                        fc_h = min(vid_h & ~1, fc_h)
                        fc_x = max(0, min(vid_w - fc_w, int(float(custom_facecam["x"]) * vid_w))) & ~1
                        fc_y = max(0, min(vid_h - fc_h, int(float(custom_facecam["y"]) * vid_h))) & ~1
                        face_info = {
                            "detected": True,
                            "crop_x": fc_x,
                            "crop_y": fc_y,
                            "crop_w": fc_w,
                            "crop_h": fc_h,
                            "position": "custom_snapshot",
                        }
                except Exception as cfe:
                    logger.warning(f"Custom facecam coordinate parse failed ({cfe}); falling back to auto-detect.")

            if not face_info.get("detected"):
                face_info = self.face_detector.detect_facecam(video_path, start_time, duration, hint_mode=mode)

            if face_info.get("detected"):
                fc_x = face_info["crop_x"]
                fc_y = face_info["crop_y"]
                fc_w = face_info["crop_w"]
                fc_h = face_info["crop_h"]
                logger.info(f"Applying facecam at {face_info.get('position')}: x={fc_x}, y={fc_y}, w={fc_w}, h={fc_h}")

                # Top: Facecam scaled cleanly to 1080x960 with Lanczos
                # Bottom: Gameplay center scaled to 1080x960 with Lanczos
                # vstack + stylish divider line
                filter_complex.append(
                    f"[0:v]crop={fc_w}:{fc_h}:{fc_x}:{fc_y},scale=1080:960:force_original_aspect_ratio=increase:flags=lanczos,crop=1080:960[facecam];"
                    f"[0:v]crop=iw*0.80:ih:iw*0.10:0,scale=1080:960:force_original_aspect_ratio=increase:flags=lanczos,crop=1080:960[gameplay];"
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

        elif mode == "podcast_split":
            segments = self.face_detector.detect_podcast_segments(video_path, start_time, duration)

            def _render_podcast_layout(in_streams: List[str], out_label: str, seg: Dict[str, Any], tag: str) -> str:
                speakers = seg.get("speakers", [])
                count = seg.get("speaker_count", 0)
                if count >= 3:
                    s1, s2, s3 = speakers[0], speakers[1], speakers[2]
                    return (
                        f"{in_streams[0]}crop={s1['crop_w']}:{s1['crop_h']}:{s1['crop_x']}:{s1['crop_y']},scale=1080:640:force_original_aspect_ratio=increase:flags=lanczos,crop=1080:640[sp1_{tag}];"
                        f"{in_streams[1]}crop={s2['crop_w']}:{s2['crop_h']}:{s2['crop_x']}:{s2['crop_y']},scale=1080:640:force_original_aspect_ratio=increase:flags=lanczos,crop=1080:640[sp2_{tag}];"
                        f"{in_streams[2]}crop={s3['crop_w']}:{s3['crop_h']}:{s3['crop_x']}:{s3['crop_y']},scale=1080:640:force_original_aspect_ratio=increase:flags=lanczos,crop=1080:640[sp3_{tag}];"
                        f"[sp1_{tag}][sp2_{tag}][sp3_{tag}]vstack=inputs=3,"
                        f"drawbox=y=637:h=6:color=0x6366f1@0.9:t=fill,drawbox=y=1277:h=6:color=0x6366f1@0.9:t=fill,setsar=1{out_label}"
                    )
                if count == 2:
                    s1, s2 = speakers[0], speakers[1]
                    return (
                        f"{in_streams[0]}crop={s1['crop_w']}:{s1['crop_h']}:{s1['crop_x']}:{s1['crop_y']},scale=1080:960:force_original_aspect_ratio=increase:flags=lanczos,crop=1080:960[sp1_{tag}];"
                        f"{in_streams[1]}crop={s2['crop_w']}:{s2['crop_h']}:{s2['crop_x']}:{s2['crop_y']},scale=1080:960:force_original_aspect_ratio=increase:flags=lanczos,crop=1080:960[sp2_{tag}];"
                        f"[sp1_{tag}][sp2_{tag}]vstack,drawbox=y=956:h=8:color=0x6366f1@0.9:t=fill,setsar=1{out_label}"
                    )
                if count == 1:
                    s1 = speakers[0]
                    return (
                        f"{in_streams[0]}crop={s1['crop_w']}:{s1['crop_h']}:{s1['crop_x']}:{s1['crop_y']},"
                        f"scale=1080:1920:force_original_aspect_ratio=increase:flags=lanczos,crop=1080:1920,setsar=1{out_label}"
                    )
                return (
                    f"{in_streams[0]}scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,boxblur=25:5[bg_{tag}];"
                    f"{in_streams[1]}scale=1080:-2:flags=lanczos[fg_{tag}];"
                    f"[bg_{tag}][fg_{tag}]overlay=(W-w)/2:(H-h)/2,setsar=1{out_label}"
                )

            if len(segments) <= 1:
                seg0 = segments[0] if segments else {"speaker_count": 0, "speakers": []}
                if seg0.get("speaker_count", 0) == 0:
                    logger.info("No podcast speakers detected. Falling back to blurred backdrop mode.")
                filter_complex.append(_render_podcast_layout(["[0:v]", "[0:v]", "[0:v]"], "[base]", seg0, "0"))
            else:
                n_seg = len(segments)
                split_labels = "".join(f"[ps_{i}]" for i in range(n_seg))
                filter_complex.append(f"[0:v]split={n_seg}{split_labels}")
                seg_outs = []
                for i, seg in enumerate(segments):
                    cnt = seg.get("speaker_count", 0)
                    trim_str = (
                        f"trim=start={seg['start']:.3f},setpts=PTS-STARTPTS"
                        if i == n_seg - 1
                        else f"trim=start={seg['start']:.3f}:end={seg['end']:.3f},setpts=PTS-STARTPTS"
                    )
                    need_streams = 3 if cnt >= 3 else (2 if cnt in (0, 2) else 1)
                    if need_streams == 1:
                        filter_complex.append(f"[ps_{i}]{trim_str}[pt_{i}]")
                        in_list = [f"[pt_{i}]"]
                    else:
                        sub_labels = [f"[pt_{i}_{k}]" for k in range(need_streams)]
                        filter_complex.append(f"[ps_{i}]{trim_str},split={need_streams}{''.join(sub_labels)}")
                        in_list = sub_labels
                    out_lbl = f"[pseg_{i}]"
                    filter_complex.append(_render_podcast_layout(in_list, out_lbl, seg, str(i)))
                    seg_outs.append(out_lbl)
                filter_complex.append(f"{''.join(seg_outs)}concat=n={n_seg}:v=1:a=0[base]")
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

        # Apply clip enhancement & prompt-driven editing directives
        plan = edit_plan or {}
        try:
            speed = round(max(0.75, min(1.35, float(plan.get("speed", 1.0)))), 2)
        except (TypeError, ValueError):
            speed = 1.0
        color_grade = str(plan.get("color_grade", "none")).lower()
        zoom_punch = bool(plan.get("zoom_punch", False))
        hook_overlay = str(plan.get("hook_overlay", "")).strip()

        # Frame-accurate PTS reset + optional speed adjustment
        if abs(speed - 1.0) > 0.01:
            filter_complex.append(f"{current_stream}setpts=(PTS-STARTPTS)/{speed}[v_pts]")
        else:
            filter_complex.append(f"{current_stream}setpts=PTS-STARTPTS[v_pts]")
        current_stream = "[v_pts]"

        # Subtle detail sharpening + optional prompt color grading
        grade_filters = ["unsharp=5:5:0.45:5:5:0.0"]
        if color_grade == "vibrant":
            grade_filters.append("eq=saturation=1.22:contrast=1.06:brightness=0.02")
        elif color_grade == "cinematic":
            grade_filters.append("eq=saturation=0.92:contrast=1.14:brightness=-0.02")
        elif color_grade == "high_contrast":
            grade_filters.append("eq=contrast=1.18:saturation=1.08")

        if zoom_punch:
            # Subtle dynamic punch-in zoom (5% scale + centered crop)
            grade_filters.append("scale=w='trunc(iw*(1+0.05*min(t/6,1))/2)*2':h='trunc(ih*(1+0.05*min(t/6,1))/2)*2':eval=frame,crop=1080:1920")

        filter_complex.append(f"{current_stream}{','.join(grade_filters)}[graded]")
        current_stream = "[graded]"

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

        # Add prompt-driven top hook banner overlay if requested
        if hook_overlay:
            clean_hook = hook_overlay.replace("'", "").replace(":", "").replace('"', '').upper()[:42]
            hook_y = 135 if series_part is not None else 65
            filter_complex.append(
                f"{current_stream}drawtext=text='{clean_hook}':font='Montserrat':fontsize=46:fontcolor=0xFFE600:"
                f"box=1:boxcolor=0x000000@0.78:boxborderw=14:borderw=4:bordercolor=0x000000:x=(w-text_w)/2:y={hook_y}[hooked]"
            )
            current_stream = "[hooked]"

        # Add ASS subtitles filter if available
        if ass_subtitles_path and os.path.exists(ass_subtitles_path):
            clean_ass = ass_subtitles_path.replace("\\", "/").replace(":", r"\:")
            filter_complex.append(
                f"{current_stream}ass='{clean_ass}'[v]"
            )
            final_v_stream = "[v]"
        else:
            final_v_stream = current_stream

        has_audio = self._has_audio_stream(video_path)
        if has_audio:
            audio_filters = ["asetpts=PTS-STARTPTS"]
            if abs(speed - 1.0) > 0.01:
                audio_filters.append(f"atempo={speed}")
            audio_filters.append("loudnorm=I=-14:TP=-1.5:LRA=11")
            filter_complex.append(f"[0:a]{','.join(audio_filters)}[a_out]")

        full_filter = ";".join(filter_complex)

        cmd = [
            "ffmpeg",
            "-y",
            "-ss", str(start_time),
            "-i", video_path,
            "-t", str(duration),
            "-filter_complex", full_filter,
            "-map", final_v_stream,
        ]
        if has_audio:
            cmd.extend(["-map", "[a_out]"])
        else:
            cmd.extend(["-map", "0:a?"])

        cmd.extend([
            "-c:v", "libx264",
            "-preset", "medium",
            "-crf", "18",
            "-pix_fmt", "yuv420p",
            "-c:a", "aac",
            "-b:a", "320k",
            "-ar", "48000",
            "-movflags", "+faststart",
            output_path
        ])

        logger.info(f"Running FFmpeg render: {' '.join(cmd)}")
        if progress_callback:
            progress_callback(30.0, "Encoding high quality 1080x1920 60fps video...")

        if cancel_check and cancel_check():
            raise InterruptedError("Export short stopped by user.")

        process = subprocess.Popen(
            cmd,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            universal_newlines=True,
            errors="replace"
        )
        stderr_tail = deque(maxlen=40)

        def _drain_stderr():
            try:
                for line in process.stderr:
                    stderr_tail.append(line.rstrip())
            except Exception:
                pass

        drain_thread = threading.Thread(target=_drain_stderr, daemon=True)
        drain_thread.start()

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
            process.wait()
            drain_thread.join(timeout=2)
            stderr = "\n".join(stderr_tail)
        finally:
            if unregister_process:
                unregister_process(process)

        if process.returncode != 0:
            logger.error(f"FFmpeg error: {stderr}")
            raise RuntimeError(f"FFmpeg export failed: {stderr[-500:] if len(stderr)>500 else stderr}")

        if progress_callback:
            progress_callback(100.0, f"Export complete: {output_filename}")

        return os.path.abspath(output_path)
