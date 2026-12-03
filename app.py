
from flask import Flask, request, send_file
from urllib.parse import urlparse
import yt_dlp
import tempfile
import shutil
import os

app = Flask(__name__)

ALLOWED_HOSTS = {
    "tiktok.com", "www.tiktok.com",
    "vm.tiktok.com", "vt.tiktok.com",
    "instagram.com", "www.instagram.com",
    "youtube.com", "www.youtube.com",
    "m.youtube.com", "youtu.be"
}

@app.route("/", methods=["GET"])
def home():
    return """
    <!DOCTYPE html>
    <html lang="ru">
    <head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <title>Video Downloader Free</title>
    <style>
    body {
        background:#101827;
        color:white;
        text-align:center;
        font-family:Arial;
        padding:40px 15px;
    }
    input {
        padding:15px;
        width:90%;
        max-width:400px;
    }
    button {
        padding:15px 30px;
        background:#0284c7;
        color:white;
        border:0;
        margin-top:15px;
    }
    </style>
    </head>
    <body>
    <h1>Video Downloader Free</h1>
    <p>TikTok • Instagram • YouTube</p>
    <form action="/download" method="POST">
    <input name="url" type="url"
    placeholder="Вставьте ссылку на видео" required>
    <br>
    <button type="submit">Скачать видео</button>
    </form>
    </body>
    </html>
    """

@app.route("/download", methods=["POST"])
def download():
    url = request.form.get("url", "").strip()
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()

    if parsed.scheme not in ("http", "https") or host not in ALLOWED_HOSTS:
        return "Неподдерживаемая ссылка."

    folder = tempfile.mkdtemp()

    try:
        options = {
            "format": "best[ext=mp4]/best",
            "outtmpl": os.path.join(folder, "video.%(ext)s"),
            "noplaylist": True,
            "max_filesize": 100 * 1024 * 1024,
            "quiet": False,
            "no_warnings": False,
            "verbose": True,
            "extractor_retries": 2,
            "retries": 2
        }

        with yt_dlp.YoutubeDL(options) as ydl:
            ydl.download([url])

        files = [
            f for f in os.listdir(folder)
            if os.path.isfile(os.path.join(folder, f))
        ]

        if not files:
            raise Exception("Видео не найдено")

        path = os.path.join(folder, files[0])

        response = send_file(
            path,
            as_attachment=True,
            download_name=files[0]
        )

        response.call_on_close(
            lambda: shutil.rmtree(folder, ignore_errors=True)
        )

        return response

    except Exception as e:
        print("DOWNLOAD ERROR:", repr(e))
        shutil.rmtree(folder, ignore_errors=True)
        return "Не удалось скачать видео. Подробности доступны в логах Render."

if __name__ == "__main__":
    app.run()
    
