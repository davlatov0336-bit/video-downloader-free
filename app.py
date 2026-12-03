from flask import Flask, request

app = Flask(__name__)

@app.route("/")
def home():
    return """
    <!DOCTYPE html>
    <html lang="ru">
    <head>
        <meta charset="UTF-8">
        <meta name="viewport" content="width=device-width, initial-scale=1">
        <title>Video Downloader Free</title>
        <link rel="stylesheet" href="/static/style.css">
    </head>
    <body>
        <div class="container">
            <h1>Video Downloader Free</h1>
            <p>Скачивание видео из TikTok, Instagram и YouTube</p>
            <form action="/download" method="POST">
                <input type="url" name="url"
                placeholder="Вставьте ссылку на видео" required>
                <button type="submit">Скачать видео</button>
            </form>
        </div>
    </body>
    </html>
    """

@app.route("/download", methods=["POST"])
def download():
    url = request.form.get("url", "").strip()

    if "tiktok.com" in url:
        return "Ссылка TikTok принята. Скачивание пока не подключено."
    elif "instagram.com" in url:
        return "Instagram пока не подключён."
    elif "youtube.com" in url or "youtu.be" in url:
        return "YouTube пока не подключён."
    return "Неподдерживаемая ссылка."

if __name__ == "__main__":
    app.run()
