from flask import Flask, request, send_file
import yt_dlp
import tempfile
import shutil
import os
from urllib.parse import urlparse
from flask import after_this_request

app = Flask(__name__)

@app.route("/")
def home():
    return """
    <html lang="ru">
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <title>Video Downloader Free</title>
    <body style="background:#101827;color:white;text-align:center;font-family:Arial;padding:40px">
    <h1>Video Downloader Free</h1>
    <p>TikTok, Instagram и YouTube</p>
    <form action="/download" method="POST">
    <input name="url" type="url" placeholder="Вставьте ссылку" required style="padding:15px;width:90%;max-width:400px">
    <br><br>
    <button style="padding:15px 30px">Скачать видео</button>
    </form>
    </body>
    </html>
    """

@app.route("/download", methods=["POST"])
def download():
    url = request.form.get("url", "").strip()
    host = urlparse(url).hostname or ""

    if host not in (
    "tiktok.com", "www.tiktok.com", "vm.tiktok.com", "vt.tiktok.com",
    "instagram.com", "www.instagram.com",
    "youtube.com", "www.youtube.com", "youtu.be", "m.youtube.com"
):

    folder = tempfile.mkdtemp()

    try:
        options = {
            "format": "best[ext=mp4]/best",
            "outtmpl": os.path.join(folder, "video.%(ext)s"),
            "noplaylist": True,
            "max_filesize": 100 * 1024 * 1024
        }

        with yt_dlp.YoutubeDL(options) as ydl:
            info = ydl.extract_info(url, download=True)
            path = ydl.prepare_filename(info)

        if not os.path.exists(path):
            raise Exception("Файл не найден")

        @after_this_request
        def cleanup(response):
            response.call_on_close(lambda: shutil.rmtree(folder, ignore_errors=True))
            return response

        return send_file(path, as_attachment=True,
                         download_name="video.mp4")

    except Exception:
        shutil.rmtree(folder, ignore_errors=True)
        return "Не удалось скачать видео. Проверьте ссылку или попробуйте позже."
