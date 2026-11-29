@echo off
setlocal
cd /d "%~dp0"

echo [TDP Clipper] Checking Docker Desktop...
docker info >nul 2>&1
if not errorlevel 1 (
    echo [TDP Clipper] Docker detected. Building and starting production container ^(GPU^)...
    docker compose -f docker-compose.prod.yml up -d --build
    if errorlevel 1 (
        echo [ERROR] Failed to start TDP Clipper container.
        pause
        exit /b 1
    )
    goto wait_ready
)

echo [TDP Clipper] Docker not available. Falling back to native Windows Python mode...

set "PY_CMD="
where python >nul 2>&1 && set "PY_CMD=python"
if not defined PY_CMD (
    where py >nul 2>&1 && set "PY_CMD=py -3"
)
if not defined PY_CMD (
    echo [ERROR] Python 3.11+ is required when Docker is not installed.
    echo         Install with: winget install Python.Python.3.11
    pause
    exit /b 1
)

where ffmpeg >nul 2>&1
if errorlevel 1 (
    echo [ERROR] FFmpeg is required when Docker is not installed.
    echo         Install with: winget install Gyan.FFmpeg
    pause
    exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
    echo [TDP Clipper] Creating virtual environment ^(.venv^)...
    %PY_CMD% -m venv .venv
    if errorlevel 1 (
        echo [ERROR] Failed to create virtual environment.
        pause
        exit /b 1
    )
)

if not exist ".venv\.deps_installed" (
    echo [TDP Clipper] Installing dependencies ^(first run^)...
    ".venv\Scripts\python.exe" -m pip install --upgrade pip
    ".venv\Scripts\python.exe" -m pip install -r requirements.txt
    if errorlevel 1 (
        echo [ERROR] Failed to install Python dependencies.
        pause
        exit /b 1
    )
    echo ok > ".venv\.deps_installed"
)

echo [TDP Clipper] Starting native server on http://localhost:8000 ...
start "TDP Clipper Server" /min ".venv\Scripts\python.exe" run.py

:wait_ready
echo [TDP Clipper] Waiting for server to become ready...
set /a tries=0
:wait_loop
set /a tries+=1
curl.exe -fsS http://localhost:8000/health >nul 2>&1
if not errorlevel 1 goto ready
if %tries% GEQ 30 (
    echo [WARN] Server is taking longer than expected to respond.
    goto open_ui
)
timeout /t 2 /nobreak >nul
goto wait_loop

:ready
echo [TDP Clipper] Ready at http://localhost:8000

:open_ui
start "" http://localhost:8000
endlocal
