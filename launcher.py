import os
import sys
import shutil
import zipfile
import subprocess
import urllib.request

DEFAULT_RELEASE_URL = (
    "https://github.com/devabhi01/TDP-Clipper/releases/latest/download/TDPClipper-win64.zip"
)


def _app_dir() -> str:
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.abspath(__file__))


def _download_with_progress(url: str, dest_path: str) -> None:
    req = urllib.request.Request(url, headers={"User-Agent": "TDPClipper-Launcher/1.0"})
    with urllib.request.urlopen(req, timeout=60) as resp, open(dest_path, "wb") as out:
        total = int(resp.headers.get("Content-Length") or 0)
        downloaded = 0
        chunk_size = 1024 * 256
        while True:
            chunk = resp.read(chunk_size)
            if not chunk:
                break
            out.write(chunk)
            downloaded += len(chunk)
            if total > 0:
                pct = downloaded * 100 // total
                mb_done = downloaded / (1024 * 1024)
                mb_tot = total / (1024 * 1024)
                print(f"\r[TDP Clipper] Downloading runtime: {pct:3d}% ({mb_done:.1f} / {mb_tot:.1f} MB)", end="", flush=True)
            else:
                print(f"\r[TDP Clipper] Downloaded {downloaded / (1024 * 1024):.1f} MB...", end="", flush=True)
    print()


def main() -> int:
    base_dir = _app_dir()
    runtime_dir = os.path.join(base_dir, "runtime")
    app_exe = os.path.join(runtime_dir, "TDPClipper", "TDPClipper.exe")
    release_url = os.environ.get("TDP_RELEASE_URL", DEFAULT_RELEASE_URL)

    if not os.path.isfile(app_exe):
        print("[TDP Clipper] First-time setup: downloading application runtime from GitHub...")
        print(f"[TDP Clipper] Source: {release_url}")
        zip_path = os.path.join(base_dir, "_tdpclipper_runtime.zip")
        tmp_dir = os.path.join(base_dir, "_runtime_tmp")
        try:
            _download_with_progress(release_url, zip_path)
            print("[TDP Clipper] Extracting files...")
            shutil.rmtree(tmp_dir, ignore_errors=True)
            with zipfile.ZipFile(zip_path, "r") as zf:
                zf.extractall(tmp_dir)
            shutil.rmtree(runtime_dir, ignore_errors=True)
            os.replace(tmp_dir, runtime_dir)
        except Exception as exc:
            print(f"\n[ERROR] Setup failed: {exc}")
            print("Please check your internet connection or upload TDPClipper-win64.zip to GitHub Releases.")
            shutil.rmtree(tmp_dir, ignore_errors=True)
            input("Press Enter to exit...")
            return 1
        finally:
            if os.path.isfile(zip_path):
                os.remove(zip_path)

        if not os.path.isfile(app_exe):
            print(f"[ERROR] Expected executable not found after extract: {app_exe}")
            input("Press Enter to exit...")
            return 1

    env = os.environ.copy()
    env["TDP_DATA_DIR"] = base_dir
    return subprocess.call([app_exe], cwd=base_dir, env=env)


if __name__ == "__main__":
    raise SystemExit(main())
