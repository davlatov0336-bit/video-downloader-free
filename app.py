import os
import re
import json
import hashlib
import tempfile
import shutil
import threading
import urllib.request
from urllib.parse import urlparse
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import requests
import yt_dlp
from supabase import create_client
from flask import Flask, request, send_file, abort

app = Flask(__name__)

TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
BASE_URL = os.environ.get("RENDER_EXTERNAL_URL", "").rstrip("/")
WEBHOOK_SECRET = hashlib.sha256(TOKEN.encode()).hexdigest()[:40] if TOKEN else ""

SUPABASE_URL = os.environ.get("SUPABASE_URL", "").strip()
SUPABASE_KEY = os.environ.get("SUPABASE_SERVICE_ROLE_KEY", "").strip()
db = create_client(SUPABASE_URL, SUPABASE_KEY) if SUPABASE_URL and SUPABASE_KEY else None

SITE_URL = "https://video-downloader-free-3cnn.onrender.com"
LOGO_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "logo.png")

FREE_LIMIT = 5
PREMIUM_PRICE = 499
PREMIUM_DAYS = 30
ADMIN_ID = 6862811936
SUPPORT_USERNAME = "Subhiddin033"
SUPPORT_URL = f"https://t.me/{SUPPORT_USERNAME}"

DESKTOP_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/140.0.0.0 Safari/537.36"
)

ALLOWED_HOSTS = {
    "tiktok.com", "www.tiktok.com", "vm.tiktok.com", "vt.tiktok.com",
    "instagram.com", "www.instagram.com",
    "youtube.com", "www.youtube.com", "m.youtube.com", "youtu.be"
}

MENU = {
    "keyboard": [
        [{"text": "📖 Как пользоваться"}, {"text": "🌐 Наш сайт"}],
        [{"text": "⭐ Premium"}, {"text": "👥 Пользователи"}],
        [{"text": "🆘 Помощь"}, {"text": "ℹ️ О боте"}]
    ],
    "resize_keyboard": True
}


def valid_url(url):
    try:
        parsed = urlparse(url)
        host = (parsed.hostname or "").lower()
        return parsed.scheme in ("http", "https") and host in ALLOWED_HOSTS
    except Exception:
        return False


def telegram_api(method, data=None, files=None):
    return requests.post(
        f"https://api.telegram.org/bot{TOKEN}/{method}",
        data=data,
        files=files,
        timeout=300
    )


def send_message(chat_id, message, keyboard=False, reply_markup=None):
    data = {"chat_id": chat_id, "text": message}
    if keyboard:
        data["reply_markup"] = json.dumps(MENU, ensure_ascii=False)
    elif reply_markup is not None:
        data["reply_markup"] = json.dumps(reply_markup, ensure_ascii=False)
    return telegram_api("sendMessage", data)


def register_user(user):
    if not db:
        raise Exception("Supabase не настроен")
    db.table("users").upsert({
        "telegram_id": user["id"],
        "username": user.get("username"),
        "first_name": user.get("first_name"),
        "last_seen_at": datetime.now(timezone.utc).isoformat()
    }, on_conflict="telegram_id").execute()


def get_user_count():
    if not db:
        raise Exception("База данных не подключена")
    result = db.table("users").select(
        "telegram_id", count="exact"
    ).limit(1).execute()
    return result.count or 0


def download_video(url, folder, max_size=None):
    options = {
        "format": "best[ext=mp4]/best",
        "outtmpl": os.path.join(folder, "video.%(ext)s"),
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
        "retries": 3,
        "fragment_retries": 3,
        "extractor_retries": 3,
        "socket_timeout": 40,
        "http_headers": {
            "User-Agent": DESKTOP_USER_AGENT,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.9"
        }
    }

    if max_size:
        options["max_filesize"] = max_size

    last_error = None
    for attempt in range(2):
        try:
            with yt_dlp.YoutubeDL(options) as ydl:
                ydl.download([url])

            downloaded = [
                f for f in os.listdir(folder)
                if os.path.isfile(os.path.join(folder, f))
                and not f.endswith((".part", ".ytdl"))
            ]
            if downloaded:
                return os.path.join(folder, downloaded[0])

            raise Exception("Видео не найдено")

        except Exception as error:
            last_error = error
            if attempt == 0:
                for name in os.listdir(folder):
                    path = os.path.join(folder, name)
                    try:
                        if os.path.isfile(path):
                            os.remove(path)
                    except OSError:
                        pass

    raise last_error
