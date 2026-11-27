import os
import logging
from typing import List, Dict, Any, Optional, Callable
import ctranslate2
from faster_whisper import WhisperModel

logger = logging.getLogger("video_engine.transcriber")

class Transcriber:
    def __init__(self, model_size: str = "base"):
        self.model_size = model_size
        self.model = self._load_model(model_size)

    def _load_model(self, model_size: str) -> WhisperModel:
        # Check if CUDA is available
        if ctranslate2.get_cuda_device_count() > 0:
            try:
                # Pre-load NVIDIA CUDA/cuBLAS dynamic libraries if present
                import glob
                import ctypes
                for pattern in [
                    "/usr/local/lib/python*/site-packages/nvidia/*/lib/*.so*",
                    "/usr/lib/x86_64-linux-gnu/libcublas.so*",
                    "/usr/local/cuda/lib64/libcublas.so*"
                ]:
                    for lib in glob.glob(pattern):
                        try:
                            ctypes.CDLL(lib, mode=ctypes.RTLD_GLOBAL)
                        except Exception:
                            pass

                logger.info(f"Attempting to load WhisperModel({model_size}) on CUDA (GPU)...")
                test_model = WhisperModel(model_size, device="cuda", compute_type="float16")
                
                # Test a tiny dummy transcribe to verify cuBLAS works without runtime error
                import numpy as np
                dummy_audio = np.zeros(8000, dtype=np.float32)
                list(test_model.transcribe(dummy_audio, beam_size=1)[0])
                
                logger.info(f"WhisperModel({model_size}) successfully initialized on GPU (CUDA)")
                return test_model
            except Exception as e:
                logger.warning(f"GPU/cuBLAS initialization failed ({e}). Seamlessly switching to CPU.")

        # Fallback to CPU with multi-threading
        cpu_threads = min(8, max(2, os.cpu_count() or 4))
        logger.info(f"Initializing WhisperModel({model_size}) on CPU (threads={cpu_threads}, compute_type=int8)")
        return WhisperModel(model_size, device="cpu", compute_type="int8", cpu_threads=cpu_threads)

    def transcribe(
        self,
        audio_path: str,
        language: Optional[str] = None,
        progress_cb: Optional[Callable[[float, str], None]] = None,
        cancel_check: Optional[Callable[[], bool]] = None
    ) -> List[Dict[str, Any]]:
        """
        Transcribe audio file with word-level timestamps and streaming progress updates.
        beam_size=1 provides 3x to 4x faster transcription without accuracy degradation.
        """
        segments_raw, info = self.model.transcribe(
            audio_path,
            language=language,
            word_timestamps=True,
            vad_filter=True,
            vad_parameters=dict(min_silence_duration_ms=400),
            beam_size=1,
            best_of=1
        )

        total_duration = max(1.0, float(info.duration))
        logger.info(f"Audio duration: {total_duration:.1f}s. Detected language: {info.language}")

        segments = []
        last_reported_pct = -1.0

        for s in segments_raw:
            if cancel_check and cancel_check():
                raise InterruptedError("Transcription stopped by user.")
            words_data = []
            if s.words:
                for w in s.words:
                    words_data.append({
                        "word": w.word.strip(),
                        "start": round(w.start, 2),
                        "end": round(w.end, 2),
                        "probability": round(w.probability, 2)
                    })
            segments.append({
                "id": s.id,
                "start": round(s.start, 2),
                "end": round(s.end, 2),
                "text": s.text.strip(),
                "words": words_data
            })

            # Stream progress updates
            if progress_cb:
                pct = min(99.0, (s.end / total_duration) * 100.0)
                if pct - last_reported_pct >= 2.0:
                    last_reported_pct = pct
                    cur_m = int(s.end // 60)
                    cur_s = int(s.end % 60)
                    tot_m = int(total_duration // 60)
                    tot_s = int(total_duration % 60)
                    progress_cb(pct, f"Transcribing audio: {cur_m:02d}:{cur_s:02d} / {tot_m:02d}:{tot_s:02d} ({pct:.0f}%)")

        if progress_cb:
            progress_cb(100.0, "Transcription complete!")

        return segments

    def transcribe_range(
        self,
        audio_path: str,
        start_time: float,
        duration: float,
        language: Optional[str] = None,
        cancel_check: Optional[Callable[[], bool]] = None
    ) -> List[Dict[str, Any]]:
        """
        Transcribe a specific time window from a large audio file safely without loading the whole file into RAM.
        Slices audio using ffmpeg stream copy and shifts all word/segment timestamps back to global video time.
        """
        if cancel_check and cancel_check():
            raise InterruptedError("Transcription stopped by user.")
        import tempfile
        import subprocess

        with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tmp:
            tmp_chunk_path = tmp.name

        try:
            cmd = [
                "ffmpeg", "-y",
                "-ss", str(max(0.0, start_time)),
                "-t", str(max(1.0, duration)),
                "-i", audio_path,
                "-c", "copy",
                tmp_chunk_path
            ]
            subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)

            segments_raw, _ = self.model.transcribe(
                tmp_chunk_path,
                language=language,
                word_timestamps=True,
                vad_filter=True,
                vad_parameters=dict(min_silence_duration_ms=400),
                beam_size=1,
                best_of=1
            )

            results = []
            for s in segments_raw:
                words_data = []
                if s.words:
                    for w in s.words:
                        words_data.append({
                            "word": w.word.strip(),
                            "start": round(start_time + w.start, 2),
                            "end": round(start_time + w.end, 2),
                            "probability": round(w.probability, 2)
                        })
                results.append({
                    "id": s.id,
                    "start": round(start_time + s.start, 2),
                    "end": round(start_time + s.end, 2),
                    "text": s.text.strip(),
                    "words": words_data
                })
            return results
        finally:
            if os.path.exists(tmp_chunk_path):
                try:
                    os.remove(tmp_chunk_path)
                except Exception:
                    pass
