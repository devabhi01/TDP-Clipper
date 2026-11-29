import os
import sys
import json
import uuid
import threading
import logging
from typing import Dict, Any, Optional, List
from fastapi import FastAPI, Request, BackgroundTasks, Form, HTTPException
from fastapi.responses import HTMLResponse, JSONResponse, FileResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel
from .engine.pipeline import VideoEnginePipeline, JobCancelledException
from .engine.youtube_uploader import YouTubeUploader

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("video_engine.server")

class JobController:
    """Manages cancellation and active subprocess termination for running clipping jobs."""
    def __init__(self, task_id: str):
        self.task_id = task_id
        self.cancel_event = threading.Event()
        self.active_processes = set()
        self.lock = threading.Lock()

    def is_cancelled(self) -> bool:
        return self.cancel_event.is_set()

    def register_process(self, proc):
        with self.lock:
            self.active_processes.add(proc)

    def unregister_process(self, proc):
        with self.lock:
            self.active_processes.discard(proc)

    def stop(self):
        self.cancel_event.set()
        with self.lock:
            for proc in list(self.active_processes):
                try:
                    proc.kill()
                except Exception:
                    pass
            self.active_processes.clear()

app = FastAPI(title="TDP Clipper")

# Mount static and templates
STATIC_DIR = os.path.join(os.path.dirname(__file__), "static")
TEMPLATES_DIR = os.path.join(os.path.dirname(__file__), "templates")
_DATA_ROOT = (
    os.environ.get("TDP_DATA_DIR")
    or (os.path.dirname(sys.executable) if getattr(sys, "frozen", False) else os.path.dirname(os.path.dirname(__file__)))
)
DOWNLOADS_DIR = os.path.join(_DATA_ROOT, "downloads")
OUTPUTS_DIR = os.path.join(_DATA_ROOT, "outputs")

os.makedirs(STATIC_DIR, exist_ok=True)
os.makedirs(TEMPLATES_DIR, exist_ok=True)
os.makedirs(DOWNLOADS_DIR, exist_ok=True)
os.makedirs(OUTPUTS_DIR, exist_ok=True)

app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
app.mount("/outputs", StaticFiles(directory=OUTPUTS_DIR), name="outputs")
templates = Jinja2Templates(directory=TEMPLATES_DIR)


@app.get("/health")
async def health_check():
    return {"status": "ok"}

# Global task manager with disk persistence
TASKS_DIR = os.path.join(OUTPUTS_DIR, ".tasks")
os.makedirs(TASKS_DIR, exist_ok=True)
tasks: Dict[str, Dict[str, Any]] = {}
_pipelines: Dict[str, VideoEnginePipeline] = {}
_job_controllers: Dict[str, JobController] = {}
yt_uploader = YouTubeUploader(storage_dir=os.path.join(OUTPUTS_DIR, ".youtube"))

def save_task(task_id: str, data: Dict[str, Any]):
    tasks[task_id] = data
    try:
        task_file = os.path.join(TASKS_DIR, f"{task_id}.json")
        with open(task_file, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)
    except Exception as e:
        logger.warning(f"Failed to persist task state: {e}")

def get_task(task_id: str) -> Optional[Dict[str, Any]]:
    if task_id in tasks:
        return tasks[task_id]
    task_file = os.path.join(TASKS_DIR, f"{task_id}.json")
    if os.path.exists(task_file):
        try:
            with open(task_file, "r", encoding="utf-8") as f:
                data = json.load(f)
                tasks[task_id] = data
                return data
        except Exception:
            pass
    return None

def get_pipeline(whisper_model: str = "tiny") -> VideoEnginePipeline:
    global _pipelines
    if whisper_model not in _pipelines:
        logger.info(f"Initializing VideoEnginePipeline with whisper_model={whisper_model}...")
        _pipelines[whisper_model] = VideoEnginePipeline(
            downloads_dir=DOWNLOADS_DIR,
            outputs_dir=OUTPUTS_DIR,
            whisper_model=whisper_model
        )
    return _pipelines[whisper_model]

class ClipRequest(BaseModel):
    url: str
    num_shorts: int = 3
    mode: str = "auto_split_facecam"
    burn_captions: bool = True
    caption_position: str = "near_facecam"
    whisper_model: str = "tiny"
    video_quality: str = "1080p"
    series_mode: bool = False
    series_title: Optional[str] = None
    full_video_series: bool = False
    delete_source: bool = True
    gemini_api_key: Optional[str] = None
    custom_prompt: Optional[str] = None
    live_capture_seconds: int = 300
    live_continuous: bool = True
    use_live_chat: bool = True
    thumbnail_style: str = "auto"
    auto_upload: Optional[bool] = None
    custom_facecam: Optional[Dict[str, float]] = None

def run_job(
    task_id: str,
    url: str,
    num_shorts: int,
    mode: str,
    burn_captions: bool,
    whisper_model: str = "tiny",
    video_quality: str = "1080p",
    series_mode: bool = False,
    series_title: Optional[str] = None,
    caption_position: str = "near_facecam",
    delete_source: bool = True,
    gemini_api_key: Optional[str] = None,
    full_video_series: bool = False,
    custom_prompt: Optional[str] = None,
    live_capture_seconds: int = 300,
    live_continuous: bool = True,
    use_live_chat: bool = True,
    thumbnail_style: str = "auto",
    auto_upload: Optional[bool] = None,
    custom_facecam: Optional[Dict[str, float]] = None
):
    cur_task = get_task(task_id) or {"id": task_id, "url": url}
    cur_task["status"] = "processing"
    cur_task["progress"] = 0.0
    cur_task["message"] = "Initializing video pipeline..."
    save_task(task_id, cur_task)

    controller = JobController(task_id)
    _job_controllers[task_id] = controller
    
    def on_progress(pct: float, msg: str, partial_results: Optional[Dict[str, Any]] = None):
        t = get_task(task_id) or {"id": task_id, "url": url}
        t["progress"] = round(pct, 1)
        t["message"] = msg
        if partial_results is not None:
            t["results"] = partial_results
        save_task(task_id, t)

    try:
        engine = get_pipeline(whisper_model=whisper_model)
        results = engine.process_youtube_video(
            url=url,
            num_shorts=num_shorts,
            framing_mode=mode,
            burn_captions=burn_captions,
            video_quality=video_quality,
            series_mode=series_mode,
            series_title=series_title,
            caption_position=caption_position,
            delete_source=delete_source,
            gemini_api_key=gemini_api_key,
            full_video_series=full_video_series,
            custom_prompt=custom_prompt,
            live_capture_seconds=live_capture_seconds,
            live_continuous=live_continuous,
            use_live_chat=use_live_chat,
            thumbnail_style=thumbnail_style,
            auto_upload=auto_upload,
            custom_facecam=custom_facecam,
            progress_cb=on_progress,
            controller=controller
        )
        t = get_task(task_id) or {"id": task_id, "url": url}
        t["status"] = "completed"
        t["progress"] = 100.0
        t["message"] = "Processing completed!"
        t["results"] = results
        save_task(task_id, t)
    except (JobCancelledException, InterruptedError) as e:
        logger.info(f"Task {task_id} cancelled by user: {e}")
        t = get_task(task_id) or {"id": task_id, "url": url}
        t["status"] = "stopped"
        t["progress"] = 0.0
        t["message"] = "Video generation was stopped by user."
        save_task(task_id, t)
    except Exception as e:
        logger.exception("Pipeline failed")
        t = get_task(task_id) or {"id": task_id, "url": url}
        t["status"] = "failed"
        t["message"] = str(e)
        save_task(task_id, t)
    finally:
        _job_controllers.pop(task_id, None)

@app.get("/", response_class=HTMLResponse)
async def index(request: Request):
    # List existing generated shorts
    existing = []
    if os.path.exists(OUTPUTS_DIR):
        for root, _, files in os.walk(OUTPUTS_DIR):
            for f in sorted(files):
                if f.endswith(".mp4"):
                    full_p = os.path.join(root, f)
                    rel_p = os.path.relpath(full_p, OUTPUTS_DIR).replace("\\", "/")
                    existing.append({
                        "filename": f,
                        "rel_path": rel_p,
                        "url": f"/outputs/{rel_p}",
                        "download_url": f"/api/download/{rel_p}",
                        "size_mb": round(os.path.getsize(full_p) / (1024 * 1024), 2)
                    })
    return templates.TemplateResponse(request=request, name="index.html", context={"existing_shorts": existing})

@app.post("/api/create")
async def create_clips(req: ClipRequest, background_tasks: BackgroundTasks):
    task_id = str(uuid.uuid4())
    task_data = {
        "id": task_id,
        "url": req.url,
        "status": "queued",
        "progress": 0.0,
        "message": "Task queued in video engine...",
        "results": None
    }
    save_task(task_id, task_data)

    background_tasks.add_task(
        run_job, 
        task_id, 
        req.url, 
        req.num_shorts, 
        req.mode, 
        req.burn_captions, 
        req.whisper_model, 
        req.video_quality,
        req.series_mode,
        req.series_title,
        req.caption_position,
        req.delete_source,
        req.gemini_api_key,
        req.full_video_series,
        req.custom_prompt,
        req.live_capture_seconds,
        req.live_continuous,
        req.use_live_chat,
        req.thumbnail_style,
        req.auto_upload,
        req.custom_facecam
    )
    return {"task_id": task_id}

class FacecamPreviewRequest(BaseModel):
    url: str
    timestamp: float = 15.0

@app.post("/api/facecam/preview")
async def preview_facecam_snapshot(req: FacecamPreviewRequest):
    """Grab a single snapshot frame from YouTube video/live stream for interactive facecam selection."""
    try:
        from .engine.downloader import YouTubeDownloader
        previews_dir = os.path.join(OUTPUTS_DIR, ".previews")
        os.makedirs(previews_dir, exist_ok=True)
        # Clean up old preview snapshots (>15 files)
        existing = sorted(
            [os.path.join(previews_dir, f) for f in os.listdir(previews_dir) if f.endswith(".jpg")],
            key=os.path.getmtime
        )
        for old_f in existing[:-10]:
            try:
                os.remove(old_f)
            except Exception:
                pass

        fname = f"snap_{uuid.uuid4().hex[:10]}.jpg"
        out_jpg = os.path.join(previews_dir, fname)
        dl = YouTubeDownloader(download_dir=DOWNLOADS_DIR)
        res = dl.capture_preview_snapshot(req.url.strip(), out_jpg, timestamp_sec=req.timestamp)
        return {
            "image_url": f"/outputs/.previews/{fname}",
            "width": res["width"],
            "height": res["height"],
            "is_live": res["is_live"],
            "duration": res["duration"],
            "title": res["title"],
        }
    except Exception as e:
        logger.exception("Facecam snapshot preview failed")
        raise HTTPException(status_code=400, detail=str(e))

@app.get("/api/status/{task_id}")
async def get_status(task_id: str):
    task = get_task(task_id)
    if not task:
        raise HTTPException(
            status_code=404, 
            detail="Task not found or server was restarted. Please start a new clipping job."
        )
    return task

@app.post("/api/stop/{task_id}")
async def stop_task(task_id: str):
    """Immediately terminate a running clipping task and kill any child processes (ffmpeg/yt-dlp)."""
    logger.info(f"Received stop request for task_id={task_id}")
    controller = _job_controllers.get(task_id)
    if controller:
        controller.stop()

    task = get_task(task_id)
    if task:
        task["status"] = "stopped"
        task["message"] = "Video generation was stopped by user."
        save_task(task_id, task)
        return {"status": "stopped", "task_id": task_id, "message": "Video generation stopped successfully."}

    return {"status": "stopped", "task_id": task_id, "message": "Task marked as stopped."}

@app.post("/api/stop-all")
async def stop_all_tasks():
    """Immediately stop all currently running clipping jobs."""
    logger.info("Received request to stop all active tasks")
    stopped = []
    for tid, controller in list(_job_controllers.items()):
        controller.stop()
        task = get_task(tid)
        if task:
            task["status"] = "stopped"
            task["message"] = "Video generation was stopped by user."
            save_task(tid, task)
        stopped.append(tid)
    return {"status": "stopped", "stopped_tasks": stopped}

@app.get("/api/download/{filename:path}")
async def download_file(filename: str):
    path = os.path.join(OUTPUTS_DIR, filename)
    if not os.path.exists(path):
        # Also fallback search if just a basename was provided
        target = os.path.basename(filename)
        for root, _, files in os.walk(OUTPUTS_DIR):
            if target in files:
                path = os.path.join(root, target)
                break
    if not os.path.exists(path):
        raise HTTPException(status_code=404, detail="File not found")
    return FileResponse(path, media_type="video/mp4", filename=os.path.basename(path))


# ==============================================================================
# YouTube Auto-Upload Configuration & OAuth 2.0 Routes
# ==============================================================================

def _build_redirect_uri(request: Request) -> str:
    base = str(request.base_url).rstrip("/")
    return f"{base}/api/youtube/oauth/callback"

class YouTubeCredentialsRequest(BaseModel):
    client_id: Optional[str] = None
    client_secret: Optional[str] = None
    client_secret_json: Optional[str] = None

class YouTubeSettingsRequest(BaseModel):
    auto_upload: bool = False
    privacy_status: str = "private"
    category_id: str = "auto"
    made_for_kids: bool = False
    upload_thumbnail: bool = True
    schedule_enabled: bool = False
    schedule_start_at: str = ""
    schedule_interval_hours: int = 4
    extra_tags: str = ""

class YouTubeManualUploadRequest(BaseModel):
    video_path: str
    title: str
    description: str = ""
    tags: Optional[List[str]] = None
    category_id: Optional[str] = None
    privacy_status: Optional[str] = None
    publish_at: Optional[str] = None
    thumbnail_path: Optional[str] = None
    meta_path: Optional[str] = None

@app.get("/youtube", response_class=HTMLResponse)
async def youtube_config_page(request: Request):
    return templates.TemplateResponse(request=request, name="youtube.html", context={})

@app.get("/api/youtube/config")
async def get_youtube_config(request: Request):
    return yt_uploader.get_public_status(redirect_uri=_build_redirect_uri(request))

@app.post("/api/youtube/credentials")
async def save_youtube_credentials(req: YouTubeCredentialsRequest):
    try:
        res = yt_uploader.save_credentials(
            client_id=req.client_id,
            client_secret=req.client_secret,
            client_secret_json=req.client_secret_json,
        )
        return {"status": "saved", **res}
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))

@app.post("/api/youtube/settings")
async def save_youtube_settings(req: YouTubeSettingsRequest):
    settings = yt_uploader.save_settings(req.model_dump())
    return {"status": "saved", "settings": settings}

@app.get("/api/youtube/oauth/start")
async def youtube_oauth_start(request: Request):
    try:
        auth_url = yt_uploader.build_auth_url(redirect_uri=_build_redirect_uri(request))
        return {"auth_url": auth_url}
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))

@app.get("/api/youtube/oauth/callback")
async def youtube_oauth_callback(request: Request, code: Optional[str] = None, error: Optional[str] = None):
    if error:
        return RedirectResponse(url=f"/youtube?error={error}")
    if not code:
        return RedirectResponse(url="/youtube?error=missing_oauth_code")
    try:
        yt_uploader.exchange_code(code=code, redirect_uri=_build_redirect_uri(request))
        return RedirectResponse(url="/youtube?connected=1")
    except Exception as e:
        logger.exception("YouTube OAuth callback error")
        import urllib.parse
        return RedirectResponse(url=f"/youtube?error={urllib.parse.quote(str(e))}")

@app.post("/api/youtube/disconnect")
async def youtube_disconnect():
    yt_uploader.disconnect()
    return {"status": "disconnected"}

@app.post("/api/youtube/test")
async def youtube_test_connection():
    try:
        ch = yt_uploader.fetch_channel_info()
        return {"status": "ok", "channel": ch}
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))

@app.get("/api/youtube/clips")
async def list_uploadable_clips():
    """List all generated Shorts with metadata from outputs/ ready for 1-click YouTube upload."""
    clips = []
    if os.path.exists(OUTPUTS_DIR):
        for root, _, files in os.walk(OUTPUTS_DIR):
            for f in sorted(files):
                if f.endswith("_meta.json"):
                    meta_p = os.path.join(root, f)
                    try:
                        with open(meta_p, "r", encoding="utf-8") as mf:
                            m = json.load(mf)
                        v_path = m.get("absolute_video_path")
                        if v_path and os.path.exists(v_path):
                            m["meta_path"] = meta_p
                            clips.append(m)
                    except Exception:
                        pass
    clips.sort(key=lambda x: os.path.getmtime(x["absolute_video_path"]), reverse=True)
    return {"clips": clips[:30]}

@app.post("/api/youtube/upload-clip")
async def upload_clip_to_youtube(req: YouTubeManualUploadRequest):
    try:
        # Resolve relative paths against OUTPUTS_DIR if needed
        v_path = req.video_path
        if not os.path.isabs(v_path):
            v_path = os.path.join(OUTPUTS_DIR, v_path.lstrip("/"))
        t_path = req.thumbnail_path
        if t_path and not os.path.isabs(t_path):
            t_path = os.path.join(OUTPUTS_DIR, t_path.lstrip("/"))

        res = yt_uploader.upload_short(
            video_path=v_path,
            title=req.title,
            description=req.description,
            tags=req.tags,
            category_id=req.category_id,
            privacy_status=req.privacy_status,
            publish_at=req.publish_at,
            thumbnail_path=t_path,
        )

        # Persist youtube_url back into _meta.json if provided
        if req.meta_path and os.path.exists(req.meta_path):
            try:
                with open(req.meta_path, "r", encoding="utf-8") as mf:
                    m = json.load(mf)
                m["youtube_video_id"] = res["video_id"]
                m["youtube_url"] = res["shorts_url"]
                if res.get("publish_at"):
                    m["youtube_publish_at"] = res["publish_at"]
                with open(req.meta_path, "w", encoding="utf-8") as mf:
                    json.dump(m, mf, indent=2, ensure_ascii=False)
            except Exception:
                pass

        return res
    except Exception as e:
        logger.exception("Manual YouTube upload failed")
        raise HTTPException(status_code=400, detail=str(e))

class YouTubeBatchScheduleRequest(BaseModel):
    start_at_utc: str = ""
    interval_hours: int = 4

@app.post("/api/youtube/schedule-batch")
async def schedule_all_ready_shorts(req: YouTubeBatchScheduleRequest):
    """Schedule all un-uploaded ready Shorts in outputs/ sequentially on YouTube."""
    if not yt_uploader.is_connected():
        raise HTTPException(status_code=400, detail="YouTube channel is not connected.")

    clips_resp = await list_uploadable_clips()
    pending = [c for c in clips_resp["clips"] if not c.get("youtube_url")]
    if not pending:
        return {"scheduled_count": 0, "results": [], "message": "No un-uploaded Shorts found."}

    # Schedule oldest-to-newest (or Part 1 -> Part N)
    pending.reverse()
    results = []
    for idx, c in enumerate(pending):
        publish_at = yt_uploader.compute_publish_at(
            index=idx,
            start_at_utc=req.start_at_utc,
            interval_hours=req.interval_hours
        )
        res = yt_uploader.upload_short(
            video_path=c["absolute_video_path"],
            title=c["title"],
            description=c.get("description", ""),
            tags=c.get("tags", []),
            category_id=c.get("youtube_category_id", "20"),
            publish_at=publish_at,
            thumbnail_path=c.get("absolute_thumbnail_path"),
        )
        meta_p = c.get("meta_path")
        if meta_p and os.path.exists(meta_p):
            try:
                with open(meta_p, "r", encoding="utf-8") as mf:
                    m = json.load(mf)
                m["youtube_video_id"] = res["video_id"]
                m["youtube_url"] = res["shorts_url"]
                m["youtube_publish_at"] = publish_at
                with open(meta_p, "w", encoding="utf-8") as mf:
                    json.dump(m, mf, indent=2, ensure_ascii=False)
            except Exception:
                pass
        results.append(res)

    return {"scheduled_count": len(results), "results": results}
