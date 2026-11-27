import os
import logging
from typing import Dict, Any, Optional, List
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
        cap = cv2.VideoCapture(video_path)
        if not cap.isOpened():
            logger.error(f"Cannot open video for facecam detection: {video_path}")
            return self._fallback_corner_crop(1920, 1080, hint_mode) if hint_mode and hint_mode != "auto_split_facecam" else {"detected": False}

        total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
        fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
        width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
        height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))

        if width <= 0 or height <= 0:
            cap.release()
            return {"detected": False}

        t_start = start_time + min(0.5, duration * 0.1)
        t_end = start_time + max(1.0, duration - min(0.5, duration * 0.1))
        sample_times = np.linspace(t_start, t_end, num_samples)

        min_face_px = max(24, int(height * 0.032))
        max_face_px = int(height * 0.55)
        detected_faces: List[Dict[str, Any]] = []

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

            # Try cascades in priority order; stop on first cascade that finds faces in this frame
            frame_faces = []
            for fname, clf in self.cascades:
                is_profile = "profile" in fname
                faces = clf.detectMultiScale(
                    enhanced,
                    scaleFactor=1.1,
                    minNeighbors=4 if not is_profile else 5,
                    minSize=(min_face_px, min_face_px),
                    maxSize=(max_face_px, max_face_px),
                )
                if len(faces) > 0:
                    frame_faces = faces
                    break

            for (x, y, w, h) in frame_faces:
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
            logger.info("No face detected in sampled frames.")
            if hint_mode and hint_mode != "auto_split_facecam":
                logger.info(f"Using manual corner fallback for {hint_mode}")
                return self._fallback_corner_crop(width, height, hint_mode)
            return {"detected": False}

        # Cluster face detections by tight spatial proximity (fixed webcams stay stationary)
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

        # Score each cluster: consistency + stationarity + corner/edge webcam prior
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

            # Edge/corner prior: gaming webcams sit in outer 38% bands
            in_edge_x = (med_cx < width * 0.35) or (med_cx > width * 0.65)
            in_edge_y = (med_cy < height * 0.38) or (med_cy > height * 0.62)
            corner_bonus = 1.45 if (in_edge_x and in_edge_y) else (1.20 if (in_edge_x or in_edge_y) else 1.0)

            stationarity = 1.0 / (1.0 + (spread / max(1.0, width * 0.02)))
            score = unique_frames * corner_bonus * (0.6 + 0.4 * stationarity)

            if score > best_score:
                best_score = score
                best_cluster = c

        if best_cluster is None:
            best_cluster = max(clusters, key=len)

        med_cx = int(np.median([f["cx"] for f in best_cluster]))
        med_cy = int(np.median([f["cy"] for f in best_cluster]))
        med_h = int(np.median([f["h"] for f in best_cluster]))

        # Frame to exact 9:8 aspect ratio (1080x960) so shoulders, mic & face fit cleanly without horizontal loss
        target_ratio = 1080.0 / 960.0  # 1.125
        crop_h = int(min(height, max(med_h * 2.8, height * 0.22)))
        crop_w = int(min(width, crop_h * target_ratio))

        # Ensure even dimensions for x264
        crop_w = max(64, crop_w & ~1)
        crop_h = max(64, crop_h & ~1)

        crop_x = int(max(0, min(width - crop_w, med_cx - crop_w // 2))) & ~1
        crop_y = int(max(0, min(height - crop_h, med_cy - int(crop_h * 0.40)))) & ~1

        pos_x = "left" if med_cx < width * 0.4 else ("right" if med_cx > width * 0.6 else "center")
        pos_y = "top" if med_cy < height * 0.4 else ("bottom" if med_cy > height * 0.6 else "center")
        position = f"{pos_y}_{pos_x}"

        unique_hits = len(set(f["frame_idx"] for f in best_cluster))
        logger.info(
            f"Auto-detected Facecam at {position}: x={crop_x}, y={crop_y}, w={crop_w}, h={crop_h} "
            f"(Face center: {med_cx}, {med_cy}, hits={unique_hits}/{num_samples})"
        )

        return {
            "detected": True,
            "crop_x": crop_x,
            "crop_y": crop_y,
            "crop_w": crop_w,
            "crop_h": crop_h,
            "position": position,
            "confidence": round(unique_hits / max(1, num_samples), 2),
        }
