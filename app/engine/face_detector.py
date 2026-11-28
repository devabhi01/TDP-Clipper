import os
import logging
from typing import Dict, Any, Optional, List, Tuple
import cv2
import numpy as np

logger = logging.getLogger("video_engine.face_detector")


class FacecamDetector:
    def __init__(self):
        cascades_dir = cv2.data.haarcascades
        self.cascades = []
        for fname in [
            "haarcascade_frontalface_alt2.xml",
            "haarcascade_frontalface_default.xml",
            "haarcascade_profileface.xml",
        ]:
            path = os.path.join(cascades_dir, fname)
            if os.path.exists(path):
                clf = cv2.CascadeClassifier(path)
                if not clf.empty():
                    self.cascades.append((fname, clf))
        self.clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))

    def _in_hint_quadrant(self, cx: float, cy: float, width: int, height: int, hint: Optional[str]) -> bool:
        if not hint or hint == "auto_split_facecam":
            return True
        if hint == "facecam_top_left":
            return cx <= width * 0.55 and cy <= height * 0.55
        if hint == "facecam_top_right":
            return cx >= width * 0.45 and cy <= height * 0.55
        if hint == "facecam_bottom_left":
            return cx <= width * 0.55 and cy >= height * 0.45
        if hint == "facecam_bottom_right":
            return cx >= width * 0.45 and cy >= height * 0.45
        return True

    def _fallback_corner_crop(self, width: int, height: int, hint: str) -> Dict[str, Any]:
        """Standard 9:8 webcam corner crop when user explicitly specifies a corner."""
        crop_h = int(height * 0.28) & ~1
        crop_w = int(crop_h * (1080.0 / 960.0)) & ~1
        margin_x = int(width * 0.015) & ~1
        margin_y = int(height * 0.02) & ~1

        if hint == "facecam_top_left":
            x, y, pos = margin_x, margin_y, "top_left"
        elif hint == "facecam_top_right":
            x, y, pos = max(0, width - crop_w - margin_x), margin_y, "top_right"
        elif hint == "facecam_bottom_left":
            x, y, pos = margin_x, max(0, height - crop_h - margin_y), "bottom_left"
        elif hint == "facecam_bottom_right":
            x, y, pos = max(0, width - crop_w - margin_x), max(0, height - crop_h - margin_y), "bottom_right"
        else:
            return {"detected": False}

        return {
            "detected": True,
            "crop_x": x & ~1,
            "crop_y": y & ~1,
            "crop_w": crop_w,
            "crop_h": crop_h,
            "position": pos,
            "confidence": 0.5,
        }

    def _sample_and_cluster_faces(
        self,
        video_path: str,
        start_time: float,
        duration: float,
        num_samples: int = 16,
        hint_mode: Optional[str] = None
    ) -> Tuple[int, int, List[List[Dict[str, Any]]]]:
        """Sample frames, run CLAHE + multi-cascade detection, and cluster faces by spatial proximity."""
        cap = cv2.VideoCapture(video_path)
        if not cap.isOpened():
            logger.error(f"Cannot open video for face detection: {video_path}")
            return 0, 0, []

        total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
        fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
        width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
        height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))

        if width <= 0 or height <= 0:
            cap.release()
            return 0, 0, []

        t_start = start_time + min(0.5, duration * 0.1)
        t_end = start_time + max(1.0, duration - min(0.5, duration * 0.1))
        sample_times = np.linspace(t_start, t_end, num_samples)

        min_face_px = max(20, int(height * 0.025))
        max_face_px = int(height * 0.55)
        detected_faces: List[Dict[str, Any]] = []

        # Corner ROI boxes (normalized: x0, y0, x1, y1) for 2x upscaled webcam detection
        corner_rois = [
            (0.0, 0.0, 0.35, 0.40),   # top-left
            (0.65, 0.0, 1.0, 0.40),   # top-right
            (0.0, 0.60, 0.35, 1.0),   # bottom-left
            (0.65, 0.60, 1.0, 1.0),   # bottom-right
        ]

        for sample_idx, t in enumerate(sample_times):
            frame_no = int(t * fps)
            if total_frames > 0 and frame_no >= total_frames:
                continue

            cap.set(cv2.CAP_PROP_POS_FRAMES, frame_no)
            ret, frame = cap.read()
            if not ret or frame is None:
                continue

            gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
            enhanced = self.clahe.apply(gray)

            frame_candidates: List[Tuple[int, int, int, int]] = []

            # 1. Scan 4 corners at 2x upscale so small corner webcams on 720p/1080p streams are caught reliably
            for rx0, ry0, rx1, ry1 in corner_rois:
                x0, y0 = int(width * rx0), int(height * ry0)
                x1, y1 = int(width * rx1), int(height * ry1)
                roi = enhanced[y0:y1, x0:x1]
                if roi.size == 0:
                    continue
                roi_2x = cv2.resize(roi, (0, 0), fx=2.0, fy=2.0, interpolation=cv2.INTER_CUBIC)
                for fname, clf in self.cascades[:2]:  # alt2 & default frontal
                    faces = clf.detectMultiScale(
                        roi_2x,
                        scaleFactor=1.08,
                        minNeighbors=4,
                        minSize=(max(32, min_face_px * 2), max(32, min_face_px * 2)),
                        maxSize=(max_face_px * 2, max_face_px * 2),
                    )
                    for (fx, fy, fw, fh) in faces:
                        frame_candidates.append((x0 + fx // 2, y0 + fy // 2, fw // 2, fh // 2))

            # 2. Full-frame scan (for non-corner / podcast / vlog speakers) without early break
            for fname, clf in self.cascades[:2]:
                faces = clf.detectMultiScale(
                    enhanced,
                    scaleFactor=1.1,
                    minNeighbors=5,
                    minSize=(max(28, int(height * 0.04)), max(28, int(height * 0.04))),
                    maxSize=(max_face_px, max_face_px),
                )
                for (fx, fy, fw, fh) in faces:
                    frame_candidates.append((int(fx), int(fy), int(fw), int(fh)))

            # Deduplicate detections within the same frame
            deduped: List[Tuple[int, int, int, int]] = []
            for (fx, fy, fw, fh) in frame_candidates:
                fcx, fcy = fx + fw / 2.0, fy + fh / 2.0
                if not any(abs(fcx - (dx + dw / 2.0)) < width * 0.05 and abs(fcy - (dy + dh / 2.0)) < height * 0.05 for (dx, dy, dw, dh) in deduped):
                    deduped.append((fx, fy, fw, fh))

            for (x, y, w, h) in deduped:
                cx = float(x + w / 2.0)
                cy = float(y + h / 2.0)
                if not self._in_hint_quadrant(cx, cy, width, height, hint_mode):
                    continue
                detected_faces.append({
                    "frame_idx": sample_idx,
                    "x": int(x),
                    "y": int(y),
                    "w": int(w),
                    "h": int(h),
                    "cx": cx,
                    "cy": cy,
                })

        cap.release()

        if not detected_faces:
            return width, height, []

        clusters: List[List[Dict[str, Any]]] = []
        cluster_threshold = max(width, height) * 0.10

        for face in detected_faces:
            matched = False
            for c in clusters:
                avg_cx = sum(f["cx"] for f in c) / len(c)
                avg_cy = sum(f["cy"] for f in c) / len(c)
                if np.hypot(face["cx"] - avg_cx, face["cy"] - avg_cy) < cluster_threshold:
                    c.append(face)
                    matched = True
                    break
            if not matched:
                clusters.append([face])

        return width, height, clusters

    def _build_crop_box(
        self,
        med_cx: int,
        med_cy: int,
        med_h: int,
        width: int,
        height: int,
        target_ratio: float,
        min_height_frac: float = 0.22,
        head_top_ratio: float = 0.40
    ) -> Dict[str, int]:
        """Compute even-dimension crop box centered on speaker/face at target aspect ratio."""
        crop_h = int(min(height, max(med_h * 2.8, height * min_height_frac)))
        crop_w = int(min(width, crop_h * target_ratio))
        crop_w = max(64, crop_w & ~1)
        crop_h = max(64, crop_h & ~1)

        crop_x = int(max(0, min(width - crop_w, med_cx - crop_w // 2))) & ~1
        crop_y = int(max(0, min(height - crop_h, med_cy - int(crop_h * head_top_ratio)))) & ~1
        return {"crop_x": crop_x, "crop_y": crop_y, "crop_w": crop_w, "crop_h": crop_h}

    def detect_facecam(
        self,
        video_path: str,
        start_time: float,
        duration: float,
        num_samples: int = 16,
        hint_mode: Optional[str] = None
    ) -> Dict[str, Any]:
        """
        Automatically detect where the streamer's facecam/webcam is located
        using multi-cascade detection, CLAHE lighting normalization, stationarity scoring,
        corner-webcam priors, and exact 9:8 (1080x960) framing.
        """
        width, height, clusters = self._sample_and_cluster_faces(
            video_path, start_time, duration, num_samples=num_samples, hint_mode=hint_mode
        )

        if not clusters:
            logger.info("No face detected in sampled frames.")
            if hint_mode and hint_mode != "auto_split_facecam":
                logger.info(f"Using manual corner fallback for {hint_mode}")
                return self._fallback_corner_crop(width or 1920, height or 1080, hint_mode)
            return {"detected": False}

        # Score each cluster: consistency + stationarity + strong corner-webcam priority
        best_cluster = None
        best_score = -1.0
        for c in clusters:
            unique_frames = len(set(f["frame_idx"] for f in c))
            if unique_frames < 2 and len(clusters) > 1:
                continue

            cxs = [f["cx"] for f in c]
            cys = [f["cy"] for f in c]
            med_cx = float(np.median(cxs))
            med_cy = float(np.median(cys))
            spread = float(np.std(cxs) + np.std(cys))

            # Strong corner webcam prior: streamer facecams live in outer corners,
            # whereas center faces are usually in-game / tournament / reaction-video subjects.
            in_edge_x = (med_cx < width * 0.34) or (med_cx > width * 0.66)
            in_edge_y = (med_cy < height * 0.38) or (med_cy > height * 0.62)
            if in_edge_x and in_edge_y:
                corner_bonus = 5.0
            elif in_edge_x or in_edge_y:
                corner_bonus = 1.5
            else:
                # Center-screen faces must be present in >=50% of frames to ever be used
                if unique_frames < max(3, num_samples // 2):
                    continue
                corner_bonus = 0.25

            stationarity = 1.0 / (1.0 + (spread / max(1.0, width * 0.02)))
            score = unique_frames * corner_bonus * (0.5 + 0.5 * stationarity)

            if score > best_score:
                best_score = score
                best_cluster = c

        if best_cluster is None:
            # If only transient center-video faces were found and no corner webcam, fall back cleanly
            logger.info("No consistent corner facecam found; falling back.")
            if hint_mode and hint_mode != "auto_split_facecam":
                return self._fallback_corner_crop(width, height, hint_mode)
            return {"detected": False}

        med_cx = int(np.median([f["cx"] for f in best_cluster]))
        med_cy = int(np.median([f["cy"] for f in best_cluster]))
        med_h = int(np.median([f["h"] for f in best_cluster]))

        box = self._build_crop_box(med_cx, med_cy, med_h, width, height, target_ratio=1080.0 / 960.0)
        pos_x = "left" if med_cx < width * 0.4 else ("right" if med_cx > width * 0.6 else "center")
        pos_y = "top" if med_cy < height * 0.4 else ("bottom" if med_cy > height * 0.6 else "center")
        position = f"{pos_y}_{pos_x}"

        unique_hits = len(set(f["frame_idx"] for f in best_cluster))
        logger.info(
            f"Auto-detected Facecam at {position}: x={box['crop_x']}, y={box['crop_y']}, w={box['crop_w']}, h={box['crop_h']} "
            f"(Face center: {med_cx}, {med_cy}, hits={unique_hits}/{num_samples})"
        )

        return {
            "detected": True,
            **box,
            "position": position,
            "confidence": round(unique_hits / max(1, num_samples), 2),
        }

    def _detect_fullframe_faces(
        self,
        enhanced_gray: np.ndarray,
        width: int,
        height: int,
    ) -> List[Tuple[int, int, int, int]]:
        """Run full-frame Haar face detection and deduplicate/filter background outliers."""
        max_face_px = int(height * 0.55)
        min_px = max(28, int(height * 0.045))
        candidates: List[Tuple[int, int, int, int]] = []

        for _, clf in self.cascades[:2]:
            faces = clf.detectMultiScale(
                enhanced_gray,
                scaleFactor=1.1,
                minNeighbors=5,
                minSize=(min_px, min_px),
                maxSize=(max_face_px, max_face_px),
            )
            for (fx, fy, fw, fh) in faces:
                candidates.append((int(fx), int(fy), int(fw), int(fh)))

        deduped: List[Tuple[int, int, int, int]] = []
        for (fx, fy, fw, fh) in candidates:
            fcx, fcy = fx + fw / 2.0, fy + fh / 2.0
            if not any(
                abs(fcx - (dx + dw / 2.0)) < width * 0.06 and abs(fcy - (dy + dh / 2.0)) < height * 0.06
                for (dx, dy, dw, dh) in deduped
            ):
                deduped.append((fx, fy, fw, fh))

        if deduped:
            max_h = max(fh for (_, _, _, fh) in deduped)
            deduped = [b for b in deduped if b[3] >= max_h * 0.45]

        return deduped

    def _cluster_shot_speakers(
        self,
        shot_frames: List[Dict[str, Any]],
        width: int,
        height: int,
        max_speakers: int = 3,
    ) -> Dict[str, Any]:
        """Determine speaker count (0-3) and crop boxes for a single contiguous camera shot."""
        if not shot_frames:
            return {"speaker_count": 0, "speakers": []}

        # Max simultaneous faces seen in any frame of this shot caps speaker_count
        # so movement or brief angle shifts never inflate a 2-person shot to 3 bands.
        frame_counts = sorted(len(fr["faces"]) for fr in shot_frames)
        co_occurring_cap = frame_counts[int(len(frame_counts) * 0.75)] if frame_counts else 0
        if co_occurring_cap <= 0:
            return {"speaker_count": 0, "speakers": []}

        clusters: List[List[Dict[str, Any]]] = []
        cluster_threshold = max(width, height) * 0.12
        for fr_idx, fr in enumerate(shot_frames):
            for (x, y, w, h) in fr["faces"]:
                cx, cy = float(x + w / 2.0), float(y + h / 2.0)
                face = {"frame_idx": fr_idx, "x": x, "y": y, "w": w, "h": h, "cx": cx, "cy": cy}
                matched = False
                for c in clusters:
                    avg_cx = sum(f["cx"] for f in c) / len(c)
                    avg_cy = sum(f["cy"] for f in c) / len(c)
                    if np.hypot(cx - avg_cx, cy - avg_cy) < cluster_threshold:
                        c.append(face)
                        matched = True
                        break
                if not matched:
                    clusters.append([face])

        min_hits = 2 if len(shot_frames) >= 4 else 1
        valid = [c for c in clusters if len(set(f["frame_idx"] for f in c)) >= min_hits]
        if not valid:
            valid = [max(clusters, key=len)]

        valid.sort(key=lambda c: len(set(f["frame_idx"] for f in c)), reverse=True)
        chosen = valid[:min(max_speakers, co_occurring_cap)]
        chosen.sort(key=lambda c: float(np.median([f["cx"] for f in c])))

        count = len(chosen)
        if count >= 3:
            target_ratio, min_h_frac = 1080.0 / 640.0, 0.45
        elif count == 2:
            target_ratio, min_h_frac = 1080.0 / 960.0, 0.42
        else:
            target_ratio, min_h_frac = 1080.0 / 1920.0, 0.70

        speakers = [
            self._build_crop_box(
                int(np.median([f["cx"] for f in c])),
                int(np.median([f["cy"] for f in c])),
                int(np.median([f["h"] for f in c])),
                width,
                height,
                target_ratio=target_ratio,
                min_height_frac=min_h_frac,
                head_top_ratio=0.38,
            )
            for c in chosen
        ]
        return {"speaker_count": count, "speakers": speakers}

    def detect_podcast_segments(
        self,
        video_path: str,
        start_time: float,
        duration: float,
        max_speakers: int = 3,
    ) -> List[Dict[str, Any]]:
        """
        Detect scene/camera cuts in a podcast clip and return contiguous timeline segments
        with per-shot speaker count (0, 1, 2, or 3) and crop boxes.
        """
        cap = cv2.VideoCapture(video_path)
        if not cap.isOpened():
            logger.error(f"Cannot open video for podcast detection: {video_path}")
            return [{"start": 0.0, "end": duration, "speaker_count": 0, "speakers": []}]

        total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
        fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
        width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
        height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))

        if width <= 0 or height <= 0 or duration <= 0:
            cap.release()
            return [{"start": 0.0, "end": max(0.1, duration), "speaker_count": 0, "speakers": []}]

        num_samples = min(48, max(8, int(round(duration / 0.5))))
        t_offsets = np.linspace(min(0.25, duration * 0.05), max(0.25, duration - min(0.25, duration * 0.05)), num_samples)

        samples: List[Dict[str, Any]] = []
        for t_rel in t_offsets:
            frame_no = int((start_time + float(t_rel)) * fps)
            if total_frames > 0 and frame_no >= total_frames:
                continue
            cap.set(cv2.CAP_PROP_POS_FRAMES, frame_no)
            ret, frame = cap.read()
            if not ret or frame is None:
                continue

            gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
            thumb = cv2.resize(gray, (64, 36)).astype(np.float32)
            enhanced = self.clahe.apply(gray)
            faces = self._detect_fullframe_faces(enhanced, width, height)
            samples.append({"t": float(t_rel), "thumb": thumb, "faces": faces})

        cap.release()

        if not samples:
            return [{"start": 0.0, "end": duration, "speaker_count": 0, "speakers": []}]

        # Split into shots at visual scene cuts (thumbnail MAD > 18.0)
        shots: List[List[Dict[str, Any]]] = [[samples[0]]]
        for s in samples[1:]:
            prev = shots[-1][-1]
            mad = float(np.mean(np.abs(s["thumb"] - prev["thumb"])))
            if mad > 18.0:
                shots.append([s])
            else:
                shots[-1].append(s)

        # Build time-bounded segments
        segments: List[Dict[str, Any]] = []
        for idx, shot in enumerate(shots):
            t0 = 0.0 if idx == 0 else (shots[idx - 1][-1]["t"] + shot[0]["t"]) / 2.0
            t1 = duration if idx == len(shots) - 1 else (shot[-1]["t"] + shots[idx + 1][0]["t"]) / 2.0
            info = self._cluster_shot_speakers(shot, width, height, max_speakers=max_speakers)
            segments.append({"start": round(t0, 3), "end": round(t1, 3), **info})

        # Merge ultra-short (<1.0s) flicker segments into neighbor, and merge identical adjacent layouts
        merged: List[Dict[str, Any]] = []
        for seg in segments:
            if merged and (seg["end"] - seg["start"]) < 1.0:
                merged[-1]["end"] = seg["end"]
                continue
            if merged and self._same_podcast_layout(merged[-1], seg, width):
                merged[-1]["end"] = seg["end"]
                continue
            merged.append(seg)

        if merged and (merged[0]["end"] - merged[0]["start"]) < 1.0 and len(merged) > 1:
            merged[1]["start"] = 0.0
            merged.pop(0)

        if merged:
            merged[0]["start"] = 0.0
            merged[-1]["end"] = round(duration, 3)

        logger.info(
            "Detected %d podcast segment(s): %s",
            len(merged),
            [(s["start"], s["end"], s["speaker_count"]) for s in merged],
        )
        return merged

    @staticmethod
    def _same_podcast_layout(a: Dict[str, Any], b: Dict[str, Any], width: int) -> bool:
        if a["speaker_count"] != b["speaker_count"]:
            return False
        if a["speaker_count"] == 0:
            return True
        tol = width * 0.08
        return all(
            abs(sa["crop_x"] - sb["crop_x"]) <= tol and abs(sa["crop_w"] - sb["crop_w"]) <= tol
            for sa, sb in zip(a["speakers"], b["speakers"])
        )

    def detect_podcast_speakers(
        self,
        video_path: str,
        start_time: float,
        duration: float,
        num_samples: int = 16,
        max_speakers: int = 3
    ) -> Dict[str, Any]:
        """
        Detect 1, 2, or 3 distinct speakers in a podcast / interview / multi-cam video
        and return properly proportioned crop boxes for stacked vertical 9:16 framing.
        """
        segs = self.detect_podcast_segments(video_path, start_time, duration, max_speakers=max_speakers)
        best = max(segs, key=lambda s: (s["speaker_count"] > 0, s["end"] - s["start"]))
        if best["speaker_count"] == 0:
            return {"detected": False, "speaker_count": 0, "speakers": []}
        return {"detected": True, "speaker_count": best["speaker_count"], "speakers": best["speakers"]}
