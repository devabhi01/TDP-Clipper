# TDP Clipper — Engineering & Agent Guidelines

Behavioral guidelines inspired by Andrej Karpathy's observations on LLM coding pitfalls, tailored for **TDP Clipper**.

## 1. Think Before Coding

- **Surface assumptions before editing.** Before writing code, state key assumptions (e.g., Docker container `/app` paths vs. Windows host paths, normalized `0..1` vs. pixel coordinates, `1080x1920` 9:16 output geometry).
- **Ask when ambiguous.** If a request has multiple valid interpretations (UI behavior, FFmpeg filter layout, fallback behavior), ask a concise clarifying question instead of guessing silently.
- **Push back on unnecessary complexity.** If a simpler approach exists, propose it first.

## 2. Simplicity First

- **Minimum code that solves the problem.** Do not add speculative abstractions, unused helper classes, or unrequested configuration knobs.
- **Avoid defensive bloat.** Do not wrap internal invariants in redundant try/except blocks or fallback chains unless an external boundary (network, `yt-dlp`, FFmpeg, user upload) can genuinely fail.
- **Keep functions focused.** If a helper is only used once and adds indirection without clarity, inline it.

## 3. Surgical Changes

- **Touch only what the task requires.** Do not refactor neighboring functions, reformat unrelated code, or alter existing UI styles/comments unless asked.
- **Clean up only your own mess.** Remove unused imports or dead variables introduced by your edit; leave pre-existing unrelated code untouched.
- **Match existing patterns.** Follow the repo's existing FastAPI, `JobController`, SSE logging, and vanilla HTML/JS conventions.

## 4. Goal-Driven Execution

- **Define verification first.** Before editing, identify how to verify the change:
  - Syntax check modified Python modules with `python -m py_compile`.
  - When Docker is running, verify the live `./app:/app/app` mount and affected endpoints/UI behavior.
- **Never claim unverified results.** Only report checks, file paths, and behaviors directly observed after the final edit.

## 5. TDP Clipper Project Guardrails

- **Live-mount compatibility:** `./app` is mounted into the container at `/app/app`. Never hardcode Windows host paths inside `app/`.
- **FFmpeg pipe safety:** Any `subprocess.Popen` capturing `stderr`/`stdout` MUST drain pipes asynchronously (e.g., via a daemon thread) so FFmpeg never deadlocks on a full pipe buffer.
- **Cooperative cancellation:** Long-running download, transcription, and rendering steps must check `JobController` cancellation state cleanly.
- **Generated media:** Keep `downloads/` and `outputs/` out of version control (`.gitignore`).
