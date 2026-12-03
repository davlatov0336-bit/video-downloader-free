import os
import re
from urllib.parse import urlparse
from flask import Flask, request, jsonify, render_template
from dotenv import load_dotenv

load_dotenv()
app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 1 * 1024 * 1024

ALLOWED_HOSTS = {
    "youtube.com", "www.youtube.com", "youtu.be", "m.youtube.com",
    "instagram.com", "www.instagram.com",
    "tiktok.com", "www.tiktok.com", "vm.tiktok.com", "vt.tiktok.com"
}

def inspect_link(raw):
    raw = (raw or "").strip()
    if not raw:
        return {"ok": False, "message": "Вставьте ссылку на видео."}
    if len(raw) > 2048:
        return {"ok": False, "message": "Ссылка слишком длинная."}
    try:
        parsed = urlparse(raw)
        host = (parsed.hostname or "").lower()
        if parsed.scheme not in ("http", "https") or host not in ALLOWED_HOSTS:
            return {"ok": False, "message": "Поддерживаются ссылки только с YouTube, Instagram и TikTok."}
    except Exception:
        return {"ok": False, "message": "Не удалось распознать ссылку."}

    platform = "YouTube" if "youtu" in host else ("Instagram" if "instagram" in host else "TikTok")
    return {
        "ok": True,
        "platform": platform,
        "message": (
            f"Распознана ссылка {platform}. Для этой платформы сервис пока не получает "
            "медиафайл автоматически. Используйте встроенную функцию сохранения/загрузки "
            "платформы либо загружайте только контент, на который у вас есть права."
        ),
        "official_url": raw
    }

@app.get("/")
def index():
    return render_template("index.html")

@app.post("/api/inspect")
def api_inspect():
    data = request.get_json(silent=True) or {}
    return jsonify(inspect_link(data.get("url")))

@app.get("/health")
def health():
    return {"status": "ok", "service": "Video Downloader Free"}

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.getenv("PORT", "5000")))
