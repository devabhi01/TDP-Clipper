@echo off
setlocal
cd /d "%~dp0"

if not exist ".venv_build\Scripts\python.exe" (
    echo [TDP Clipper] Creating build environment...
    python -m venv .venv_build || exit /b 1
    ".venv_build\Scripts\python.exe" -m pip install --upgrade pip || exit /b 1
    ".venv_build\Scripts\python.exe" -m pip install pyinstaller -r requirements.txt || exit /b 1
)

if not exist "bin\ffmpeg.exe" (
    echo [TDP Clipper] Downloading FFmpeg essentials for bundling...
    mkdir bin 2>nul
    powershell -NoProfile -Command "Invoke-WebRequest -Uri 'https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip' -OutFile 'bin\ffmpeg.zip'; Expand-Archive -Path 'bin\ffmpeg.zip' -DestinationPath 'bin\tmp' -Force; $exe = Get-ChildItem -Path 'bin\tmp' -Recurse -Filter 'ffmpeg.exe' | Select-Object -First 1; $probe = Get-ChildItem -Path 'bin\tmp' -Recurse -Filter 'ffprobe.exe' | Select-Object -First 1; Copy-Item $exe.FullName 'bin\ffmpeg.exe' -Force; Copy-Item $probe.FullName 'bin\ffprobe.exe' -Force; Remove-Item 'bin\ffmpeg.zip','bin\tmp' -Recurse -Force"
    if not exist "bin\ffmpeg.exe" (
        echo [ERROR] Failed to download FFmpeg.
        exit /b 1
    )
)

echo [TDP Clipper] 1/2 Building tiny bootstrapper dist\TDPClipper.exe ...
".venv_build\Scripts\python.exe" -m PyInstaller --noconfirm --clean --onefile ^
    --name TDPClipper ^
    --distpath dist ^
    launcher.py || exit /b 1

echo [TDP Clipper] 2/2 Building full runtime bundle for GitHub Release (dist\TDPClipper-win64.zip)...
".venv_build\Scripts\python.exe" -m PyInstaller --noconfirm --clean --onedir ^
    --name TDPClipper ^
    --distpath build\release ^
    --add-data "app\templates;app\templates" ^
    --add-data "app\static;app\static" ^
    --add-binary "bin\ffmpeg.exe;." ^
    --add-binary "bin\ffprobe.exe;." ^
    --collect-all faster_whisper ^
    --collect-all ctranslate2 ^
    --collect-all cv2 ^
    --collect-all nvidia ^
    --hidden-import uvicorn.logging ^
    --hidden-import uvicorn.loops.auto ^
    --hidden-import uvicorn.protocols.http.auto ^
    --hidden-import uvicorn.lifespan.on ^
    run.py || exit /b 1

powershell -NoProfile -Command "Compress-Archive -Path 'build\release\TDPClipper' -DestinationPath 'dist\TDPClipper-win64.zip' -Force" || exit /b 1

echo.
echo [TDP Clipper] Release artifacts ready:
echo   1. Share with users : dist\TDPClipper.exe
echo   2. Upload to GitHub : dist\TDPClipper-win64.zip
endlocal
