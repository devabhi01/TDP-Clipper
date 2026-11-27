import os
import logging
from typing import Dict, Any, Optional, Tuple, List
import cv2
import numpy as np

logger = logging.getLogger("video_engine.face_detector")

class FacecamDetector:
    def __init__(self):
        cascade_path = cv2.data.haarcascades + "haarcascade_frontalface_default.xml"
        self.face_cascade = cv2.CascadeClassifier(cascade_path)

    def detect_facecam(
        self,
        video_path: str,
        start_time: float,
        duration: float,
        num_samples: int = 10
    ) -> Dict[str, Any]:
        """
        Automatically detect where the streamer's facecam/webcam is located
        by sampling frames across the clip and finding clustered face detections.
        """
        cap = cv2.VideoCapture(video_path)
        if not cap.isOpened():
            logger.error(f"Cannot open video for facecam detection: {video_path}")
            return {"detected": False}

        total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
        fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
        width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
        height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))

        sample_times = np.linspace(start_time + 1.0, start_time + max(2.0, duration - 1.0), num_samples)
        detected_faces = []

        for t in sample_times:
            frame_no = int(t * fps)
            if frame_no >= total_frames:
                continue

            cap.set(cv2.CAP_PROP_POS_FRAMES, frame_no)
            ret, frame = cap.read()
            if not ret or frame is None:
                continue

            gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
            # Detect faces: streamer faces are usually clear and prominent
            faces = self.face_cascade.detectMultiScale(
                gray,
                scaleFactor=1.15,
                minNeighbors=5,
                minSize=(int(height * 0.08), int(height * 0.08))
            )

            for (x, y, w, h) in faces:
                detected_faces.append({
                    "x": int(x),
                    "y": int(y),
                    "w": int(w),
                    "h": int(h),
                    "cx": int(x + w / 2),
                    "cy": int(y + h / 2)
                })

        cap.release()

        if not detected_faces:
            logger.info("No face detected in sampled frames.")
            return {"detected": False}

        # Cluster face detections by spatial proximity to find the fixed streamer webcam
        # Gaming webcams remain stationary while in-game faces move or disappear
        clusters: List[List[Dict[str, int]]] = []
        cluster_threshold = max(width, height) * 0.15

        for face in detected_faces:
            matched = False
            for c in clusters:
                avg_cx = sum(f["cx"] for f in c) / len(c)
                avg_cy = sum(f["cy"] for f in c) / len(c)
                dist = np.hypot(face["cx"] - avg_cx, face["cy"] - avg_cy)
                if dist < cluster_threshold:
                    c.append(face)
                    matched = True
                    break
            if not matched:
                clusters.append([face])

        # Pick the cluster with the most detections (highest consistency)
        clusters.sort(key=lambda c: len(c), reverse=True)
        best_cluster = clusters[0]

        # Calculate median face coordinates
        med_cx = int(np.median([f["cx"] for f in best_cluster]))
        med_cy = int(np.median([f["cy"] for f in best_cluster]))
        med_w = int(np.median([f["w"] for f in best_cluster]))
        med_h = int(np.median([f["h"] for f in best_cluster]))

        # Expand box around face to capture shoulders and streamer backdrop
        # 16:9 facecam aspect ratio desired (e.g. width = 16/9 * height)
        crop_h = int(min(height, med_h * 2.5))
        crop_w = int(min(width, crop_h * (16.0 / 9.0)))

        crop_x = int(max(0, min(width - crop_w, med_cx - crop_w // 2)))
        crop_y = int(max(0, min(height - crop_h, med_cy - int(crop_h * 0.45))))

        # Determine quadrant location for logging & UI
        pos_x = "left" if med_cx < width * 0.4 else ("right" if med_cx > width * 0.6 else "center")
        pos_y = "top" if med_cy < height * 0.4 else ("bottom" if med_cy > height * 0.6 else "center")
        position = f"{pos_y}_{pos_x}"

        logger.info(f"Auto-detected Facecam at {position}: x={crop_x}, y={crop_y}, w={crop_w}, h={crop_h} (Face center: {med_cx}, {med_cy})")

        return {
            "detected": True,
            "crop_x": crop_x,
            "crop_y": crop_y,
            "crop_w": crop_w,
            "crop_h": crop_h,
            "position": position,
            "confidence": len(best_cluster) / max(1, num_samples)
        }
