
import os
import re
import json
import hashlib
import tempfile
import shutil
import threading
import urllib.request
from urllib.parse import urlparse
from datetime import datetime, timedelta, timezone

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

ALLOWED_HOSTS = {
    "tiktok.com", "www.tiktok.com", "vm.tiktok.com", "vt.tiktok.com",
    "instagram.com", "www.instagram.com",
    "youtube.com", "www.youtube.com", "m.youtube.com", "youtu.be"
}

MENU = {
    "keyboard": [
        [{"text": "📖 Как пользоваться"}, {"text": "🌐 Наш сайт"}],
        [{"text": "⭐ Premium"}, {"text": "ℹ️ О боте"}]
    ],
    "resize_keyboard": True
}


def valid_url(url):
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    return parsed.scheme in ("http", "https") and host in ALLOWED_HOSTS


def telegram_api(method, data=None, files=None):
    return requests.post(
        f"https://api.telegram.org/bot{TOKEN}/{method}",
        data=data,
        files=files,
        timeout=300
    )


def send_message(chat_id, message, keyboard=False):
    data = {"chat_id": chat_id, "text": message}
    if keyboard:
        data["reply_markup"] = json.dumps(MENU, ensure_ascii=False)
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


def download_video(url, folder, max_size=None):
    options = {
        "format": "best[ext=mp4]/best",
        "outtmpl": os.path.join(folder, "video.%(ext)s"),
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
        "retries": 2
    }

    if max_size:
        options["max_filesize"] = max_size

    with yt_dlp.YoutubeDL(options) as ydl:
        ydl.download([url])

    files = [
        f for f in os.listdir(folder)
        if os.path.isfile(os.path.join(folder, f))
    ]

    if not files:
        raise Exception("Видео не найдено")

    return os.path.join(folder, files[0])


def reserve_download(user_id):
    if not db:
        raise Exception("База данных не подключена")

    result = db.rpc(
        "reserve_download",
        {"p_telegram_id": user_id}
    ).execute()

    return result.data


def refund_download(user_id, usage_date):
    if db and usage_date:
        db.rpc(
            "refund_download",
            {
                "p_telegram_id": user_id,
                "p_usage_date": usage_date
            }
        ).execute()


def send_premium_invoice(chat_id, user_id):
    payload = f"premium30:{user_id}"

    response = telegram_api("sendInvoice", {
        "chat_id": chat_id,
        "title": "Video Downloader Premium",
        "description": "Безлимитные скачивания на 30 дней",
        "payload": payload,
        "provider_token": "",
        "currency": "XTR",
        "prices": json.dumps([
            {"label": "Premium на 30 дней", "amount": PREMIUM_PRICE}
        ]),
        "start_parameter": "premium30"
    })

    if not response.ok or not response.json().get("ok"):
        print("INVOICE ERROR:", response.text)
        send_message(chat_id, "Не удалось создать счёт. Попробуй позже.")


def handle_pre_checkout(query):
    query_id = query["id"]
    user_id = query.get("from", {}).get("id")
    payload = query.get("invoice_payload", "")

    valid = (
        user_id is not None
        and payload == f"premium30:{user_id}"
        and query.get("currency") == "XTR"
        and query.get("total_amount") == PREMIUM_PRICE
    )

    telegram_api("answerPreCheckoutQuery", {
        "pre_checkout_query_id": query_id,
        "ok": str(valid).lower(),
        **({} if valid else {
            "error_message": "Счёт недействителен. Создай новый счёт."
        })
    })


def handle_successful_payment(message):
    user = message.get("from", {})
    user_id = user.get("id")
    payment = message.get("successful_payment", {})

    if not user_id:
        return

    if (
        payment.get("currency") != "XTR"
        or payment.get("total_amount") != PREMIUM_PRICE
        or payment.get("invoice_payload") != f"premium30:{user_id}"
    ):
        send_message(message["chat"]["id"], "Не удалось проверить платёж. Обратись в поддержку.")
        return

    try:
        register_user(user)

        charge_id = payment["telegram_payment_charge_id"]

        db.table("payments").insert({
            "telegram_id": user_id,
            "telegram_payment_charge_id": charge_id,
            "amount": payment["total_amount"],
            "currency": payment["currency"]
        }).execute()

        current = db.table("users").select(
            "premium_until"
        ).eq("telegram_id", user_id).single().execute()

        now = datetime.now(timezone.utc)
        old_expiry = current.data.get("premium_until")

        if old_expiry:
            expiry = datetime.fromisoformat(
                old_expiry.replace("Z", "+00:00")
            )
        else:
            expiry = now

        if expiry < now:
            expiry = now

        new_expiry = expiry + timedelta(days=PREMIUM_DAYS)

        db.table("users").update({
            "premium_until": new_expiry.isoformat()
        }).eq("telegram_id", user_id).execute()

        send_message(
            message["chat"]["id"],
            "🎉 Оплата успешно получена!\n\n"
            "⭐ Premium активирован на 30 дней.\n"
            "Теперь у тебя безлимитные скачивания!",
            True
        )

    except Exception as error:
        print("PAYMENT PROCESSING ERROR:", repr(error))
        send_message(
            message["chat"]["id"],
            "Платёж получен, но возникла ошибка активации. "
            "Не оплачивай повторно. Обратись в поддержку."
        )


def process_telegram_update(update):
    message = update.get("message") or update.get("edited_message")

    if update.get("pre_checkout_query"):
        handle_pre_checkout(update["pre_checkout_query"])
        return

    if not message:
        return

    chat_id = message["chat"]["id"]
    user = message.get("from", {})
    user_id = user.get("id")
    text = message.get("text", "").strip()

    if message.get("successful_payment"):
        handle_successful_payment(message)
        return

    try:
        if user_id:
            register_user(user)

        if text.startswith("/start"):
            send_message(
                chat_id,
                "Привет! 👋 Добро пожаловать в Video Downloader Free 2026!\n\n"
                "Отправь публичную ссылку на видео из TikTok или Instagram.\n\n"
                "🎁 Бесплатно: 5 скачиваний в сутки.\n"
                "⭐ Premium: безлимит на 30 дней за 499 Stars.",
                True
            )
            return

        if text.startswith("/help") or text == "📖 Как пользоваться":
            send_message(
                chat_id,
                "📖 Как пользоваться:\n\n"
                "1. Открой TikTok или Instagram.\n"
                "2. Скопируй ссылку на публичное видео.\n"
                "3. Отправь ссылку мне.\n"
                "4. Получи видео!\n\n"
                "🎁 Бесплатный лимит: 5 видео в сутки.",
                True
            )
            return

        if text.startswith("/about") or text == "ℹ️ О боте":
            send_message(
                chat_id,
                "ℹ️ Video Downloader Free 2026\n\n"
                "Бот для скачивания публичных видео.\n"
                "Бесплатно — 5 скачиваний в сутки.\n"
                "Premium — 499 Stars за 30 дней без ограничений.",
                True
            )
            return

        if text == "🌐 Наш сайт":
            send_message(chat_id, "🌐 Наш сайт:\n" + SITE_URL, True)
            return

        if text == "⭐ Premium" or text.startswith("/premium"):
            send_premium_invoice(chat_id, user_id)
            return

        match = re.search(r"https?://\S+", text)

        if not match:
            send_message(
                chat_id,
                "Отправь ссылку на публичное видео из TikTok или Instagram. 👇",
                True
            )
            return

        url = match.group(0).rstrip(".,!?)]}")

        if not valid_url(url):
            send_message(
                chat_id,
                "Пока поддерживаются TikTok и Instagram. YouTube настраивается.",
                True
            )
            return

        if not db:
            send_message(chat_id, "База данных временно недоступна. Попробуй позже.")
            return

        quota = reserve_download(user_id)

        if not quota.get("allowed"):
            send_message(
                chat_id,
                "⛔ Ты использовал все 5 бесплатных скачиваний на сегодня.\n\n"
                "⭐ Получи безлимит на 30 дней за 499 Telegram Stars.\n"
                "Нажми кнопку «⭐ Premium».",
                True
            )
            return

        usage_date = quota.get("usage_date")
        premium = quota.get("premium", False)

        send_message(chat_id, "⏳ Скачиваю видео. Подожди немного...")

        folder = tempfile.mkdtemp()

        try:
            path = download_video(url, folder, 49 * 1024 * 1024)

            with open(path, "rb") as video:
                method = "sendVideo" if path.lower().endswith(".mp4") else "sendDocument"
                file_key = "video" if method == "sendVideo" else "document"

                result = telegram_api(
                    method,
                    data={"chat_id": chat_id},
                    files={file_key: video}
                )

            if not result.ok or not result.json().get("ok"):
                raise Exception("Telegram не смог отправить видео")

            try:
                host = urlparse(url).hostname or "unknown"
                db.table("download_events").insert({
                    "telegram_id": user_id,
                    "source": host
                }).execute()
            except Exception as stats_error:
                print("DOWNLOAD STATS ERROR:", repr(stats_error))

            if not premium:
                send_message(
                    chat_id,
                    f"🎁 Осталось бесплатных скачиваний сегодня: {quota.get('remaining', 0)}"
                )

        except Exception:
            if not premium:
                refund_download(user_id, usage_date)
            raise

        finally:
            shutil.rmtree(folder, ignore_errors=True)

    except Exception as error:
        print("TELEGRAM ERROR:", repr(error))

        try:
            send_message(
                chat_id,
                "Не удалось скачать это видео. Попробуй другую публичную ссылку.",
                True
            )
        except Exception:
            pass


@app.route("/", methods=["GET"])
def home():
    return """
    <!DOCTYPE html>
    <html lang="ru">
    <head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <title>Video Downloader Free 2026</title>
    <style>
    * {box-sizing:border-box}
    body {
        background:linear-gradient(135deg,#101827,#172554);
        color:white;
        text-align:center;
        font-family:Arial,sans-serif;
        padding:40px 15px;
        margin:0;
        min-height:100vh;
    }
    .logo {
        width:180px;
        height:180px;
        object-fit:contain;
        border-radius:50%;
        margin:10px auto 20px;
        display:block;
    }
    h1 {font-size:28px;margin:10px 0}
    p {color:#cbd5e1}
    input {
        padding:15px;
        width:90%;
        max-width:400px;
        border:0;
        border-radius:8px;
        margin-top:15px;
    }
    button {
        padding:15px 30px;
        background:#0284c7;
        color:white;
        border:0;
        border-radius:8px;
        margin-top:15px;
        font-weight:bold;
        cursor:pointer;
    }
    .telegram {margin-top:30px}
    </style>
    </head>
    <body>
    <img class="logo" src="/logo.png" alt="Video Downloader Free 2026">
    <h1>Video Downloader Free 2026</h1>
    <p>TikTok • Instagram • YouTube</p>
    <form action="/download" method="POST">
    <input name="url" type="url" placeholder="Вставьте ссылку на видео" required>
    <br>
    <button type="submit">Скачать видео</button>
    </form>
    <p class="telegram">Telegram: @VideoDownloaderFree2026Bot</p>
    </body>
    </html>
    """


@app.route("/logo.png")
def logo():
    if not os.path.isfile(LOGO_PATH):
        abort(404)
    return send_file(LOGO_PATH, mimetype="image/png")


@app.route("/download", methods=["POST"])
def download():
    url = request.form.get("url", "").strip()

    if not valid_url(url):
        return "Неподдерживаемая ссылка."

    folder = tempfile.mkdtemp()

    try:
        path = download_video(url, folder, 100 * 1024 * 1024)

        response = send_file(
            path,
            as_attachment=True,
            download_name=os.path.basename(path)
        )

        response.call_on_close(
            lambda: shutil.rmtree(folder, ignore_errors=True)
        )

        return response

    except Exception as error:
        print("WEBSITE DOWNLOAD ERROR:", repr(error))
        shutil.rmtree(folder, ignore_errors=True)
        return "Не удалось скачать видео. Попробуйте другую публичную ссылку."


@app.route("/telegram-webhook", methods=["POST"])
def telegram_webhook():
    if not WEBHOOK_SECRET:
        return "Bot token missing", 503

    supplied = request.headers.get(
        "X-Telegram-Bot-Api-Secret-Token", ""
    )

    if supplied != WEBHOOK_SECRET:
        return "Forbidden", 403

    update = request.get_json(silent=True) or {}

    threading.Thread(
        target=process_telegram_update,
        args=(update,),
        daemon=True
    ).start()

    return "OK", 200


def register_webhook():
    if not TOKEN or not BASE_URL:
        print("Webhook not configured")
        return

    payload = json.dumps({
        "url": BASE_URL + "/telegram-webhook",
        "secret_token": WEBHOOK_SECRET,
        "allowed_updates": ["message", "pre_checkout_query"]
    }).encode()

    req = urllib.request.Request(
        f"https://api.telegram.org/bot{TOKEN}/setWebhook",
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST"
    )

    try:
        with urllib.request.urlopen(req, timeout=20) as response:
            print("TELEGRAM WEBHOOK:", response.read().decode())
    except Exception as error:
        print("WEBHOOK SETUP ERROR:", repr(error))


register_webhook()

if __name__ == "__main__":
    app.run()
                 
