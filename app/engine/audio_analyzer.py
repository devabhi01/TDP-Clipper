import os
import wave
import subprocess
import numpy as np
import logging
from typing import Tuple, List

logger = logging.getLogger("video_engine.audio_analyzer")

class AudioAnalyzer:
    def __init__(self, sample_rate: int = 16000):
        self.sample_rate = sample_rate

    def extract_audio(self, video_path: str, output_wav: str) -> str:
        """Extract audio from video to standard 16kHz 16-bit PCM mono wav."""
        if os.path.exists(output_wav) and os.path.getsize(output_wav) > 1024 * 1024:
            logger.info(f"Audio wav already exists at {output_wav}. Skipping extraction.")
            return output_wav

        cmd = [
            "ffmpeg",
            "-y",
            "-i", video_path,
            "-vn",
            "-acodec", "pcm_s16le",
            "-ar", str(self.sample_rate),
            "-ac", "1",
            output_wav
        ]
        res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        if res.returncode != 0:
            raise RuntimeError(f"FFmpeg audio extraction failed: {res.stderr.decode('utf-8', errors='ignore')}")
        return output_wav

    def analyze_energy_curve(self, wav_path: str, window_sec: float = 1.0) -> Tuple[np.ndarray, np.ndarray]:
        """
        Compute RMS energy profile over window_sec intervals in a memory-efficient streaming manner.
        Reads frames in small sequential windows to keep memory usage under 2 MB even for 10-hour videos.
        Returns:
            times: 1D array of timestamp centers (seconds)
            normalized_energy: 1D array of normalized energy [0.0, 1.0]
        """
        energies = []
        times = []

        with wave.open(wav_path, "rb") as wf:
            framerate = wf.getframerate()
            n_channels = wf.getnchannels()
            sampwidth = wf.getsampwidth()

            if sampwidth == 2:
                dtype = np.int16
                max_val = 32768.0
            elif sampwidth == 4:
                dtype = np.int32
                max_val = 2147483648.0
            elif sampwidth == 1:
                dtype = np.uint8
                max_val = 128.0
            else:
                dtype = np.int16
                max_val = 32768.0

            frames_per_window = int(framerate * window_sec)
            cur_time = 0.5 * window_sec

            while True:
                raw = wf.readframes(frames_per_window)
                if not raw:
                    break
                chunk = np.frombuffer(raw, dtype=dtype)
                if n_channels > 1:
                    chunk = chunk[::n_channels]
                if len(chunk) == 0:
                    break
                norm_chunk = chunk.astype(np.float32) / max_val
                rms = float(np.sqrt(np.mean(norm_chunk ** 2) + 1e-9))
                energies.append(rms)
                times.append(cur_time)
                cur_time += window_sec

        energies = np.array(energies, dtype=np.float32)
        times = np.array(times, dtype=np.float32)

        if len(energies) == 0:
            return np.array([0.0], dtype=np.float32), np.array([0.0], dtype=np.float32)

        # Normalize energies to [0, 1] using robust percentile scaling
        p10 = np.percentile(energies, 10)
        p95 = np.percentile(energies, 95)
        if p95 > p10:
            norm = np.clip((energies - p10) / (p95 - p10), 0.0, 1.0)
        else:
            norm = np.zeros_like(energies)

        # Dynamic Contrast (Local Energy Burst vs surrounding 60s background baseline)
        # Prevents flat loud music from being falsely scored as viral excitement;
        # emphasizes sharp screams, sudden reactions, laughter, and high-octane action peaks.
        if len(norm) > 40:
            kernel_size = min(61, len(norm) if len(norm) % 2 != 0 else len(norm) - 1)
            kernel = np.ones(kernel_size, dtype=np.float32) / float(kernel_size)
            baseline = np.convolve(norm, kernel, mode="same")
            burst = np.clip(norm - baseline, 0.0, 1.0)
            # Composite excitement: 35% absolute volume + 65% dynamic surprise burst
            excitement = np.clip(0.35 * norm + 0.65 * (burst * 2.2), 0.0, 1.0)
        else:
            excitement = norm

        return times, excitement
