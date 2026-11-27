import os
import json
import uuid
import threading
import logging
from typing import Dict, Any, Optional
from fastapi import FastAPI, Request, BackgroundTasks, Form, HTTPException
from fastapi.responses import HTMLResponse, JSONResponse, FileResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel
from .engine.pipeline import VideoEnginePipeline, JobCancelledException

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

app = FastAPI(title="Viral Shorts Video Engine")

# Mount static and templates
STATIC_DIR = os.path.join(os.path.dirname(__file__), "static")
TEMPLATES_DIR = os.path.join(os.path.dirname(__file__), "templates")
DOWNLOADS_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), "downloads")
OUTPUTS_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), "outputs")

os.makedirs(STATIC_DIR, exist_ok=True)
os.makedirs(TEMPLATES_DIR, exist_ok=True)
os.makedirs(DOWNLOADS_DIR, exist_ok=True)
os.makedirs(OUTPUTS_DIR, exist_ok=True)

app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
app.mount("/outputs", StaticFiles(directory=OUTPUTS_DIR), name="outputs")
templates = Jinja2Templates(directory=TEMPLATES_DIR)

# Global task manager with disk persistence
TASKS_DIR = os.path.join(OUTPUTS_DIR, ".tasks")
os.makedirs(TASKS_DIR, exist_ok=True)
tasks: Dict[str, Dict[str, Any]] = {}
_pipelines: Dict[str, VideoEnginePipeline] = {}
_job_controllers: Dict[str, JobController] = {}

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
    live_capture_seconds: int = 180
    use_live_chat: bool = True
    thumbnail_style: str = "auto"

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
    live_capture_seconds: int = 180,
    use_live_chat: bool = True,
    thumbnail_style: str = "auto"
):
    cur_task = get_task(task_id) or {"id": task_id, "url": url}
    cur_task["status"] = "processing"
    cur_task["progress"] = 0.0
    cur_task["message"] = "Initializing video pipeline..."
    save_task(task_id, cur_task)

    controller = JobController(task_id)
    _job_controllers[task_id] = controller
    
    def on_progress(pct: float, msg: str):
        t = get_task(task_id) or {"id": task_id, "url": url}
        t["progress"] = round(pct, 1)
        t["message"] = msg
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
            use_live_chat=use_live_chat,
            thumbnail_style=thumbnail_style,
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
        req.use_live_chat,
        req.thumbnail_style
    )
    return {"task_id": task_id}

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
