import os
import json
import time
import datetime
import logging
import urllib.parse
from typing import Dict, Any, List, Optional
import requests

logger = logging.getLogger("video_engine.youtube_uploader")

GOOGLE_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
YT_CHANNELS_URL = "https://www.googleapis.com/youtube/v3/channels"
YT_UPLOAD_URL = "https://www.googleapis.com/upload/youtube/v3/videos"
YT_THUMBNAIL_URL = "https://www.googleapis.com/upload/youtube/v3/thumbnails/set"

YOUTUBE_SCOPES = [
    "https://www.googleapis.com/auth/youtube.upload",
    "https://www.googleapis.com/auth/youtube.readonly",
]

DEFAULT_SETTINGS = {
    "auto_upload": False,
    "privacy_status": "private",
    "category_id": "auto",
    "made_for_kids": False,
    "upload_thumbnail": True,
    "schedule_enabled": False,
    "schedule_start_at": "",
    "schedule_interval_hours": 4,
    "extra_tags": "",
}


class YouTubeUploader:
    """
    Manages Google OAuth 2.0 credentials, channel connection, automation settings,
    resumable video uploads, thumbnail uploads, and upload history for YouTube Shorts.
    """

    def __init__(self, storage_dir: str):
        self.storage_dir = storage_dir
        os.makedirs(self.storage_dir, exist_ok=True)
        self.config_path = os.path.join(self.storage_dir, "youtube_config.json")
        self.history_path = os.path.join(self.storage_dir, "upload_history.json")

    def _load_config(self) -> Dict[str, Any]:
        if os.path.exists(self.config_path):
            try:
                with open(self.config_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    if isinstance(data, dict):
                        return data
            except Exception as e:
                logger.warning(f"Failed to read YouTube config: {e}")
        return {
            "client_id": "",
            "client_secret": "",
            "access_token": "",
            "refresh_token": "",
            "token_expiry": 0,
            "channel": None,
            "settings": dict(DEFAULT_SETTINGS),
        }

    def _save_config(self, cfg: Dict[str, Any]):
        with open(self.config_path, "w", encoding="utf-8") as f:
            json.dump(cfg, f, indent=2, ensure_ascii=False)

    def _load_history(self) -> List[Dict[str, Any]]:
        if os.path.exists(self.history_path):
            try:
                with open(self.history_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    if isinstance(data, list):
                        return data
            except Exception:
                pass
        return []

    def _append_history(self, entry: Dict[str, Any]):
        history = self._load_history()
        history.insert(0, entry)
        history = history[:100]
        with open(self.history_path, "w", encoding="utf-8") as f:
            json.dump(history, f, indent=2, ensure_ascii=False)

    def get_settings(self) -> Dict[str, Any]:
        cfg = self._load_config()
        merged = dict(DEFAULT_SETTINGS)
        merged.update(cfg.get("settings") or {})
        return merged

    def is_connected(self) -> bool:
        cfg = self._load_config()
        return bool(cfg.get("client_id") and cfg.get("client_secret") and (cfg.get("refresh_token") or cfg.get("access_token")))

    def get_public_status(self, redirect_uri: str) -> Dict[str, Any]:
        cfg = self._load_config()
        secret = cfg.get("client_secret", "")
        masked_secret = (secret[:4] + "..." + secret[-4:]) if len(secret) > 8 else ("****" if secret else "")
        return {
            "has_credentials": bool(cfg.get("client_id") and cfg.get("client_secret")),
            "client_id": cfg.get("client_id", ""),
            "client_secret_masked": masked_secret,
            "connected": self.is_connected(),
            "channel": cfg.get("channel"),
            "settings": self.get_settings(),
            "redirect_uri": redirect_uri,
            "history": self._load_history()[:25],
        }

    def save_credentials(
        self,
        client_id: Optional[str] = None,
        client_secret: Optional[str] = None,
        client_secret_json: Optional[str] = None
    ) -> Dict[str, Any]:
        cfg = self._load_config()
        if client_secret_json and client_secret_json.strip():
            parsed = json.loads(client_secret_json.strip())
            block = parsed.get("web") or parsed.get("installed") or parsed
            cid = block.get("client_id", "").strip()
            csec = block.get("client_secret", "").strip()
            if not cid or not csec:
                raise ValueError("Invalid Google client_secret.json: missing client_id or client_secret.")
            cfg["client_id"] = cid
            cfg["client_secret"] = csec
        else:
            if client_id is not None and client_id.strip():
                cfg["client_id"] = client_id.strip()
            if client_secret is not None and client_secret.strip() and "..." not in client_secret:
                cfg["client_secret"] = client_secret.strip()

        if not cfg.get("client_id") or not cfg.get("client_secret"):
            raise ValueError("Both Client ID and Client Secret are required.")

        self._save_config(cfg)
        return {"has_credentials": True, "client_id": cfg["client_id"]}

    def save_settings(self, new_settings: Dict[str, Any]) -> Dict[str, Any]:
        cfg = self._load_config()
        cur = dict(DEFAULT_SETTINGS)
        cur.update(cfg.get("settings") or {})

        for k in DEFAULT_SETTINGS:
            if k in new_settings:
                cur[k] = new_settings[k]

        if cur["privacy_status"] not in {"private", "unlisted", "public"}:
            cur["privacy_status"] = "private"
        try:
            cur["schedule_interval_hours"] = max(1, min(168, int(cur.get("schedule_interval_hours", 4))))
        except (TypeError, ValueError):
            cur["schedule_interval_hours"] = 4

        cfg["settings"] = cur
        self._save_config(cfg)
        return cur

    def compute_publish_at(
        self,
        index: int = 0,
        start_at_utc: Optional[str] = None,
        interval_hours: int = 4
    ) -> str:
        """
        Compute a valid future UTC ISO-8601 publishAt timestamp for YouTube Data API v3.
        If start_at_utc is empty or in the past, defaults to 15 minutes from now.
        """
        now_utc = datetime.datetime.utcnow()
        min_start = now_utc + datetime.timedelta(minutes=15)
        base_dt = min_start

        if start_at_utc and str(start_at_utc).strip():
            raw = str(start_at_utc).strip().rstrip("Z")
            try:
                parsed = datetime.datetime.fromisoformat(raw)
                if parsed.tzinfo is not None:
                    parsed = parsed.astimezone(datetime.timezone.utc).replace(tzinfo=None)
                if parsed > min_start:
                    base_dt = parsed
            except ValueError:
                pass

        target_dt = base_dt + datetime.timedelta(hours=max(0, int(index)) * max(1, int(interval_hours or 4)))
        return target_dt.strftime("%Y-%m-%dT%H:%M:%SZ")

    def build_auth_url(self, redirect_uri: str, state: str = "yt_connect") -> str:
        cfg = self._load_config()
        if not cfg.get("client_id"):
            raise ValueError("Please save your Google OAuth Client ID and Client Secret first.")
        params = {
            "client_id": cfg["client_id"],
            "redirect_uri": redirect_uri,
            "response_type": "code",
            "scope": " ".join(YOUTUBE_SCOPES),
            "access_type": "offline",
            "prompt": "consent",
            "include_granted_scopes": "true",
            "state": state,
        }
        return f"{GOOGLE_AUTH_URL}?{urllib.parse.urlencode(params)}"

    def exchange_code(self, code: str, redirect_uri: str) -> Dict[str, Any]:
        cfg = self._load_config()
        if not cfg.get("client_id") or not cfg.get("client_secret"):
            raise ValueError("OAuth client credentials are missing.")

        resp = requests.post(
            GOOGLE_TOKEN_URL,
            data={
                "code": code,
                "client_id": cfg["client_id"],
                "client_secret": cfg["client_secret"],
                "redirect_uri": redirect_uri,
                "grant_type": "authorization_code",
            },
            timeout=30,
        )
        if resp.status_code != 200:
            raise RuntimeError(f"OAuth token exchange failed ({resp.status_code}): {resp.text}")

        tok = resp.json()
        cfg["access_token"] = tok["access_token"]
        if tok.get("refresh_token"):
            cfg["refresh_token"] = tok["refresh_token"]
        cfg["token_expiry"] = time.time() + int(tok.get("expires_in", 3600)) - 60
        self._save_config(cfg)

        channel = self.fetch_channel_info()
        return {"connected": True, "channel": channel}

    def _get_valid_access_token(self) -> str:
        cfg = self._load_config()
        if not cfg.get("client_id") or not cfg.get("client_secret"):
            raise ValueError("YouTube OAuth credentials are not configured.")

        if cfg.get("access_token") and time.time() < float(cfg.get("token_expiry", 0)):
            return cfg["access_token"]

        refresh_token = cfg.get("refresh_token")
        if not refresh_token:
            raise ValueError("YouTube channel is not connected or refresh token is missing. Please reconnect.")

        resp = requests.post(
            GOOGLE_TOKEN_URL,
            data={
                "client_id": cfg["client_id"],
                "client_secret": cfg["client_secret"],
                "refresh_token": refresh_token,
                "grant_type": "refresh_token",
            },
            timeout=30,
        )
        if resp.status_code != 200:
            raise RuntimeError(f"Failed to refresh YouTube access token ({resp.status_code}): {resp.text}")

        tok = resp.json()
        cfg["access_token"] = tok["access_token"]
        cfg["token_expiry"] = time.time() + int(tok.get("expires_in", 3600)) - 60
        self._save_config(cfg)
        return cfg["access_token"]

    def fetch_channel_info(self) -> Optional[Dict[str, Any]]:
        token = self._get_valid_access_token()
        resp = requests.get(
            YT_CHANNELS_URL,
            params={"part": "snippet,statistics", "mine": "true"},
            headers={"Authorization": f"Bearer {token}"},
            timeout=20,
        )
        if resp.status_code != 200:
            raise RuntimeError(f"YouTube channel lookup failed ({resp.status_code}): {resp.text}")

        items = resp.json().get("items") or []
        if not items:
            raise RuntimeError("No YouTube channel found on the authenticated Google account.")

        ch = items[0]
        snippet = ch.get("snippet", {})
        stats = ch.get("statistics", {})
        thumbs = snippet.get("thumbnails", {})
        avatar = (thumbs.get("default") or thumbs.get("medium") or {}).get("url", "")

        info = {
            "id": ch.get("id"),
            "title": snippet.get("title", "Connected Channel"),
            "custom_url": snippet.get("customUrl", ""),
            "avatar": avatar,
            "subscribers": stats.get("subscriberCount", "0"),
            "video_count": stats.get("videoCount", "0"),
        }
        cfg = self._load_config()
        cfg["channel"] = info
        self._save_config(cfg)
        return info

    def disconnect(self):
        cfg = self._load_config()
        cfg["access_token"] = ""
        cfg["refresh_token"] = ""
        cfg["token_expiry"] = 0
        cfg["channel"] = None
        self._save_config(cfg)

    def upload_short(
        self,
        video_path: str,
        title: str,
        description: str,
        tags: Optional[List[str]] = None,
        category_id: Optional[str] = None,
        privacy_status: Optional[str] = None,
        publish_at: Optional[str] = None,
        made_for_kids: Optional[bool] = None,
        thumbnail_path: Optional[str] = None
    ) -> Dict[str, Any]:
        """
        Upload a Short to YouTube using Data API v3 Resumable Upload,
        and optionally set its custom thumbnail.
        """
        if not os.path.exists(video_path):
            raise FileNotFoundError(f"Video file not found: {video_path}")

        settings = self.get_settings()
        token = self._get_valid_access_token()

        eff_privacy = privacy_status or settings["privacy_status"]
        if publish_at:
            # YouTube requires privacyStatus='private' when publishAt is specified
            eff_privacy = "private"

        eff_category = settings["category_id"]
        if eff_category == "auto" or not eff_category:
            eff_category = str(category_id or "20")

        eff_kids = settings["made_for_kids"] if made_for_kids is None else bool(made_for_kids)

        # Merge clip tags + extra default tags from YouTube config
        final_tags = list(tags or [])
        extra_raw = settings.get("extra_tags", "")
        if extra_raw:
            for t in extra_raw.split(","):
                clean = t.strip().lstrip("#")
                if clean and clean.lower() not in {x.lower() for x in final_tags}:
                    final_tags.append(clean)
        # Keep total tag characters under 480
        capped_tags, total_len = [], 0
        for t in final_tags:
            if total_len + len(t) + 1 <= 480:
                capped_tags.append(t)
                total_len += len(t) + 1

        clean_title = (title or "Viral Short #Shorts").strip()[:100]
        clean_desc = (description or "#Shorts").strip()[:4950]

        status_body: Dict[str, Any] = {
            "privacyStatus": eff_privacy,
            "selfDeclaredMadeForKids": eff_kids,
        }
        if publish_at:
            status_body["publishAt"] = publish_at

        metadata = {
            "snippet": {
                "title": clean_title,
                "description": clean_desc,
                "tags": capped_tags,
                "categoryId": eff_category,
            },
            "status": status_body,
        }

        file_size = os.path.getsize(video_path)
        init_headers = {
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json; charset=UTF-8",
            "X-Upload-Content-Length": str(file_size),
            "X-Upload-Content-Type": "video/mp4",
        }

        logger.info(f"Initiating YouTube resumable upload: {clean_title} ({file_size} bytes)")
        init_resp = requests.post(
            f"{YT_UPLOAD_URL}?uploadType=resumable&part=snippet,status",
            headers=init_headers,
            json=metadata,
            timeout=30,
        )
        if init_resp.status_code not in (200, 201):
            raise RuntimeError(f"YouTube upload init failed ({init_resp.status_code}): {init_resp.text}")

        upload_session_url = init_resp.headers.get("Location")
        if not upload_session_url:
            raise RuntimeError("YouTube did not return an upload Location header.")

        # Stream-upload in 4 MB chunks
        chunk_size = 4 * 1024 * 1024
        video_id = None
        with open(video_path, "rb") as vf:
            offset = 0
            while offset < file_size:
                chunk = vf.read(chunk_size)
                if not chunk:
                    break
                end_byte = offset + len(chunk) - 1
                put_headers = {
                    "Content-Length": str(len(chunk)),
                    "Content-Range": f"bytes {offset}-{end_byte}/{file_size}",
                    "Content-Type": "video/mp4",
                }
                put_resp = requests.put(upload_session_url, headers=put_headers, data=chunk, timeout=120)
                if put_resp.status_code in (200, 201):
                    video_id = put_resp.json().get("id")
                    break
                elif put_resp.status_code == 308:
                    offset = end_byte + 1
                else:
                    raise RuntimeError(f"YouTube chunk upload failed ({put_resp.status_code}): {put_resp.text}")

        if not video_id:
            raise RuntimeError("YouTube upload finished without returning a video ID.")

        # Optional custom thumbnail upload
        thumb_uploaded = False
        warning = None
        if settings.get("upload_thumbnail", True) and thumbnail_path and os.path.exists(thumbnail_path):
            try:
                with open(thumbnail_path, "rb") as tf:
                    t_resp = requests.post(
                        f"{YT_THUMBNAIL_URL}?videoId={video_id}",
                        headers={
                            "Authorization": f"Bearer {token}",
                            "Content-Type": "image/jpeg",
                        },
                        data=tf.read(),
                        timeout=30,
                    )
                if t_resp.status_code in (200, 201):
                    thumb_uploaded = True
                else:
                    warning = f"Video uploaded, but thumbnail skipped ({t_resp.status_code}): channel verification may be required for custom thumbnails."
                    logger.warning(warning)
            except Exception as te:
                warning = f"Video uploaded, thumbnail upload warning: {te}"
                logger.warning(warning)

        result = {
            "success": True,
            "video_id": video_id,
            "title": clean_title,
            "privacy_status": eff_privacy,
            "publish_at": publish_at,
            "youtube_url": f"https://www.youtube.com/watch?v={video_id}",
            "shorts_url": f"https://youtube.com/shorts/{video_id}",
            "thumbnail_uploaded": thumb_uploaded,
            "warning": warning,
            "uploaded_at": datetime.datetime.utcnow().isoformat() + "Z",
        }
        self._append_history(result)
        logger.info(f"YouTube upload complete: {result['shorts_url']}")
        return result
