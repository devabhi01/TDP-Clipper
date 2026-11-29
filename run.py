import os
import sys
import site
import time
import threading
import urllib.request
import webbrowser
import uvicorn


def _register_runtime_paths() -> None:
    """Expose bundled FFmpeg and NVIDIA CUDA/cuDNN DLLs on Windows."""
    if os.name != "nt":
        return
    roots = list(site.getsitepackages())
    if getattr(sys, "frozen", False):
        meipass = getattr(sys, "_MEIPASS", os.path.dirname(sys.executable))
        exe_dir = os.path.dirname(sys.executable)
        for p in (meipass, exe_dir, os.path.join(meipass, "bin"), os.path.join(exe_dir, "bin")):
            if os.path.isdir(p):
                os.environ["PATH"] = p + os.pathsep + os.environ.get("PATH", "")
        roots.insert(0, meipass)

    for root in roots:
        for sub in ("nvidia\\cublas\\bin", "nvidia\\cudnn\\bin"):
            dll_dir = os.path.join(root, sub)
            if os.path.isdir(dll_dir):
                os.add_dll_directory(dll_dir)
                os.environ["PATH"] = dll_dir + os.pathsep + os.environ.get("PATH", "")


def _open_browser_when_ready(port: int) -> None:
    url = f"http://127.0.0.1:{port}/health"
    for _ in range(45):
        try:
            urllib.request.urlopen(url, timeout=1)
            print(f"\n[TDP Clipper] Ready at http://localhost:{port} — keep this window open while clipping.\n")
            webbrowser.open(f"http://localhost:{port}")
            return
        except Exception:
            time.sleep(1)


def _load_env_file(path: str = ".env") -> None:
    """Load key=value pairs from .env without overriding existing environment variables."""
    if not os.path.isfile(path):
        return
    with open(path, "r", encoding="utf-8") as fh:
        for raw in fh:
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, val = line.split("=", 1)
            key = key.strip()
            val = val.strip().strip('"').strip("'")
            if key:
                os.environ.setdefault(key, val)


def main() -> None:
    _load_env_file()
    _register_runtime_paths()
    host = os.environ.get("HOST", "0.0.0.0")
    port = int(os.environ.get("PORT", "8000"))
    log_level = os.environ.get("LOG_LEVEL", "info").lower()

    if getattr(sys, "frozen", False):
        threading.Thread(target=_open_browser_when_ready, args=(port,), daemon=True).start()

    from app.main import app as asgi_app

    # Single worker is required because active JobController state lives in memory.
    uvicorn.run(
        asgi_app,
        host=host,
        port=port,
        log_level=log_level,
        proxy_headers=True,
        forwarded_allow_ips="*",
    )


if __name__ == "__main__":
    main()
