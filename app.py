from flask import Flask, render_template, request

app = Flask(__name__)

@app.route("/")
def home():
    return render_template("index.html")

@app.route("/download", methods=["POST"])
def download():
    url = request.form.get("url", "").strip()

    if "tiktok.com" in url:
        return "Ссылка TikTok принята. Функция скачивания пока разрабатывается."

    elif "instagram.com" in url:
        return "Instagram пока не подключён."

    elif "youtube.com" in url or "youtu.be" in url:
        return "YouTube пока не подключён."

    return "Неподдерживаемая ссылка."

if __name__ == "__main__":
    app.run()
