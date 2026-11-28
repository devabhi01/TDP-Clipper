---
name: karpathy-guidelines
description: >-
  Apply Andrej Karpathy-style behavioral guidelines (Think Before Coding, Simplicity First,
  Surgical Changes, Goal-Driven Execution) when planning, implementing, or reviewing changes
  in TDP Clipper.
---

# Karpathy Guidelines for TDP Clipper

Use this checklist before and during any non-trivial code change in **TDP Clipper**.

## 1. Think Before Coding

- State assumptions explicitly before writing code:
  - Coordinate spaces (normalized `0..1` facecam box vs. source video pixels vs. `1080x1920` output).
  - Execution environment (Docker container `/app` with `ffmpeg`, `cv2`, `faster_whisper`, `yt_dlp` vs. Windows host).
- If two interpretations exist (e.g., crop vs. scale, auto-detect vs. manual override), ask the user before implementing.

## 2. Simplicity First

- Prefer direct, readable Python (FastAPI, OpenCV, FFmpeg CLI args) and vanilla JS/CSS over heavy abstractions.
- Do not introduce new dependencies to `requirements.txt` or `Dockerfile` unless the task genuinely requires them.
- Avoid speculative hooks, unused options, or multi-layer wrappers around single FFmpeg/OpenCV calls.

## 3. Surgical Changes

- Scope diffs strictly to the requested feature or bugfix.
- Preserve existing comments, docstrings, and unrelated UI/pipeline logic.
- Do not mix behavioral changes with formatting/style cleanups in unrelated sections.

## 4. Goal-Driven Execution

1. Identify the exact acceptance criteria and failure modes (e.g., FFmpeg stderr pipe deadlock, stale snapshot dimensions, SSE stream disconnect).
2. Implement the minimal change.
3. Verify:
   - Run `python -m py_compile` on every modified `.py` file.
   - If Docker is running, test the affected endpoint or UI flow against the live `./app:/app/app` mount.
   - Check `git diff` to confirm every changed line belongs to the task.
