import os
import re
import json
import hashlib
import tempfile
import shutil
import threading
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
    "tiktok.com",
    "www.tiktok.com",
    "vm.tiktok.com",
    "vt.tiktok.com",
    "instagram.com",
    "www.instagram.com",
    "youtube.com",
    "www.youtube.com",
    "m.youtube.com",
    "youtu.be"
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
    data = {
        "chat_id": chat_id,
        "text": message
    }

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
        },
        # YouTube: try several player clients and allow EJS scripts as fallback.
        "extractor_args": {
            "youtube": {
                "player_client": ["web", "mweb", "tv"]
            }
        },
        "js_runtimes": {
            "deno": {}
        },
        "remote_components": ["ejs:npm"]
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
    if not user_id:
        send_message(
            chat_id,
            "Не удалось определить пользователя. Нажми /start."
        )
        return

    payload = f"premium30:{user_id}"

    response = telegram_api("sendInvoice", {
        "chat_id": chat_id,
        "title": "Video Downloader Premium",
        "description": "Безлимитные скачивания на 30 дней",
        "payload": payload,
        "provider_token": "",
        "currency": "XTR",
        "prices": json.dumps([
            {
                "label": "Premium на 30 дней",
                "amount": PREMIUM_PRICE
            }
        ]),
        "start_parameter": "premium30"
    })

    if not response.ok or not response.json().get("ok"):
        print("INVOICE ERROR:", response.text)
        send_message(
            chat_id,
            "Не удалось создать счёт. Попробуй позже."
        )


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

    data = {
        "pre_checkout_query_id": query_id,
        "ok": str(valid).lower()
    }

    if not valid:
        data["error_message"] = (
            "Счёт недействителен. Создай новый счёт."
        )

    response = telegram_api("answerPreCheckoutQuery", data)

    if not response.ok:
        print("PRE-CHECKOUT ERROR:", response.text)


def handle_successful_payment(message):
    user = message.get("from", {})
    user_id = user.get("id")
    payment = message.get("successful_payment", {})
    chat_id = message["chat"]["id"]

    if not user_id:
        return

    if (
        payment.get("currency") != "XTR"
        or payment.get("total_amount") != PREMIUM_PRICE
        or payment.get("invoice_payload") != f"premium30:{user_id}"
    ):
        send_message(
            chat_id,
            "Не удалось проверить платёж. Обратись в поддержку."
        )
        return

    try:
        register_user(user)

        result = db.rpc(
            "activate_premium_payment",
            {
                "p_telegram_id": user_id,
                "p_charge_id": payment["telegram_payment_charge_id"],
                "p_amount": payment["total_amount"],
                "p_currency": payment["currency"]
            }
        ).execute()

        data = result.data

        if isinstance(data, list):
            data = data[0] if data else {}

        if not data or not data.get("activated"):
            send_message(
                chat_id,
                "Этот платёж уже обработан. "
                "Повторная активация не требуется.",
                True
            )
            return

        expiry = data.get("premium_until", "")

        send_message(
            chat_id,
            "🎉 Оплата успешно получена!\n\n"
            "⭐ Premium активирован на 30 дней.\n"
            "Безлимитные скачивания доступны!\n\n"
            f"Дата окончания: {expiry}",
            True
        )

    except Exception as error:
        print("PAYMENT PROCESSING ERROR:", repr(error))

        send_message(
            chat_id,
            "⚠️ Платёж получен, но активация не завершена. "
            "Не оплачивай повторно. Напиши в поддержку: "
            f"@{SUPPORT_USERNAME}"
        )


def send_admin_stats(chat_id):
    if not db:
        send_message(
            chat_id,
            "База данных временно недоступна."
        )
        return

    try:
        now = datetime.now(timezone.utc)

        local_now = now.astimezone(
            ZoneInfo("Asia/Dushanbe")
        )

        local_midnight = local_now.replace(
            hour=0,
            minute=0,
            second=0,
            microsecond=0
        ).astimezone(timezone.utc)

        users_result = db.table("users").select(
            "telegram_id", count="exact"
        ).limit(1).execute()

        users_total = users_result.count or 0

        new_users_result = db.table("users").select(
            "telegram_id", count="exact"
        ).gte(
            "created_at",
            local_midnight.isoformat()
        ).limit(1).execute()

        new_users = new_users_result.count or 0

        downloads_result = db.table("download_events").select(
            "id", count="exact"
        ).limit(1).execute()

        downloads_total = downloads_result.count or 0

        premium_result = db.table("users").select(
            "telegram_id", count="exact"
        ).gt(
            "premium_until",
            now.isoformat()
        ).limit(1).execute()

        premium_active = premium_result.count or 0

        payments_result = db.table("payments").select(
            "amount", count="exact"
        ).execute()

        payments = payments_result.data or []
        payments_count = payments_result.count or len(payments)

        stars_total = sum(
            int(item.get("amount", 0))
            for item in payments
        )

        send_message(
            chat_id,
            "📊 Статистика Video Downloader Free 2026\n\n"
            f"👥 Всего пользователей: {users_total}\n"
            f"🆕 Новых сегодня: {new_users}\n"
            f"⬇️ Всего скачиваний: {downloads_total}\n"
            f"⭐ Активных Premium: {premium_active}\n"
            f"💳 Успешных платежей: {payments_count}\n"
            f"🌟 Получено Stars: {stars_total}",
            True
        )

    except Exception as error:
        print("STATS ERROR:", repr(error))
        send_message(
            chat_id,
            "Не удалось получить статистику. Проверь логи Render."
        )


def process_telegram_update(update):
    if update.get("pre_checkout_query"):
        handle_pre_checkout(update["pre_checkout_query"])
        return

    message = update.get("message") or update.get("edited_message")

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
            try:
                total_users = get_user_count()
                count_text = (
                    f"\n👥 Уже с нами: {total_users} пользователей!"
                )
            except Exception as stats_error:
                print("PUBLIC USER COUNT ERROR:", repr(stats_error))
                count_text = ""

            send_message(
                chat_id,
                "Привет! 👋 Добро пожаловать в "
                "Video Downloader Free 2026!\n\n"
                "Отправь публичную ссылку на видео "
                "из TikTok, Instagram или YouTube.\n\n"
                "🎁 Бесплатно: 5 скачиваний в сутки.\n"
                "⭐ Premium: безлимит на 30 дней за 499 Stars."
                + count_text,
                True
            )
            return

        if text.startswith("/help") or text == "📖 Как пользоваться":
            send_message(
                chat_id,
                "📖 Как пользоваться:\n\n"
                "1. Открой TikTok, Instagram или YouTube.\n"
                "2. Скопируй ссылку на публичное видео.\n"
                "3. Отправь ссылку мне.\n"
                "4. Получи видео!\n\n"
                "🎁 Бесплатный лимит: 5 видео в сутки.",
                True
            )
            return

        if text == "🆘 Помощь":
            send_message(
                chat_id,
                "🆘 Нужна помощь?\n\n"
                "Нажми кнопку ниже, чтобы написать "
                "администратору напрямую.",
                reply_markup={
                    "inline_keyboard": [[
                        {
                            "text": "✉️ Написать в поддержку",
                            "url": SUPPORT_URL
                        }
                    ]]
                }
            )
            return

        if text == "👥 Пользователи":
            total_users = get_user_count()

            send_message(
                chat_id,
                "👥 Наше сообщество растёт!\n\n"
                f"Сейчас ботом пользуются {total_users} пользователей. 🎉",
                True
            )
            return

        if text.startswith("/stats"):
            if user_id != ADMIN_ID:
                send_message(
                    chat_id,
                    "⛔ Эта команда доступна только администратору."
                )
                return

            send_admin_stats(chat_id)
            return

        if text.startswith("/about") or text == "ℹ️ О боте":
            try:
                total_users = get_user_count()
                count_text = f"\n👥 Пользователей: {total_users}"
            except Exception:
                count_text = ""

            send_message(
                chat_id,
                "ℹ️ Video Downloader Free 2026\n\n"
                "Бот для скачивания публичных видео.\n"
                "Бесплатно — 5 скачиваний в сутки.\n"
                "Premium — 499 Stars за 30 дней без ограничений."
                + count_text,
                True
            )
            return

        if text == "🌐 Наш сайт":
            send_message(
                chat_id,
                "🌐 Наш сайт:\n" + SITE_URL,
                True
            )
            return

        if text == "⭐ Premium" or text.startswith("/premium"):
            send_premium_invoice(chat_id, user_id)
            return

        match = re.search(r"https?://\S+", text)

        if not match:
            send_message(
                chat_id,
                "Отправь ссылку на публичное видео "
                "из TikTok, Instagram или YouTube. 👇",
                True
            )
            return

        url = match.group(0).rstrip(".,!?)]}")

        if not valid_url(url):
            send_message(
                chat_id,
                "Поддерживаются публичные видео из "
                "TikTok, Instagram и YouTube.",
                True
            )
            return

        if not db:
            send_message(
                chat_id,
                "База данных временно недоступна. Попробуй позже."
            )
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

        send_message(
            chat_id,
            "⏳ Скачиваю видео. Подожди немного..."
        )

        folder = tempfile.mkdtemp()

        try:
            path = download_video(
                url,
                folder,
                49 * 1024 * 1024
            )

            with open(path, "rb") as video:
                method = (
                    "sendVideo"
                    if path.lower().endswith(".mp4")
                    else "sendDocument"
                )

                file_key = (
                    "video"
                    if method == "sendVideo"
                    else "document"
                )

                result = telegram_api(
                    method,
                    data={"chat_id": chat_id},
                    files={file_key: video}
                )

            if not result.ok or not result.json().get("ok"):
                raise Exception(
                    "Telegram не смог отправить видео"
                )

            try:
                host = urlparse(url).hostname or "unknown"

                db.table("download_events").insert({
                    "telegram_id": user_id,
                    "source": host
                }).execute()

            except Exception as stats_error:
                print(
                    "DOWNLOAD STATS ERROR:",
                    repr(stats_error)
                )

            if not premium:
                send_message(
                    chat_id,
                    "🎁 Осталось бесплатных скачиваний сегодня: "
                    f"{quota.get('remaining', 0)}"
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
                "Не удалось скачать это видео. "
                "Попробуй другую публичную ссылку.",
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
    h1 {
        font-size:28px;
        margin:10px 0;
    }
    p {
        color:#cbd5e1;
    }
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
    .telegram {
        margin-top:30px;
    }
    </style>
    </head>
    <body>
    <img class="logo" src="/logo.png" alt="Video Downloader Free 2026">

    <h1>Video Downloader Free 2026</h1>

    <p>TikTok • Instagram • YouTube</p>

    <form action="/download" method="POST">
    <input
        name="url"
        type="url"
        placeholder="Вставьте ссылку на видео"
        required
    >
    <br>
    <button type="submit">Скачать видео</button>
    </form>

    <p class="telegram">
        Telegram: @VideoDownloaderFree2026Bot
    </p>
    </body>
    </html>
    """


@app.route("/logo.png", methods=["GET"])
def logo():
    if not os.path.isfile(LOGO_PATH):
        abort(404)

    return send_file(
        LOGO_PATH,
        mimetype="image/png"
    )


@app.route("/download", methods=["POST"])
def download():
    url = request.form.get("url", "").strip()

    if not valid_url(url):
        return "Неподдерживаемая ссылка.", 400

    folder = tempfile.mkdtemp()

    try:
        path = download_video(
            url,
            folder,
            100 * 1024 * 1024
        )

        response = send_file(
            path,
            as_attachment=True,
            download_name=os.path.basename(path)
        )

        response.call_on_close(
            lambda: shutil.rmtree(
                folder,
                ignore_errors=True
            )
        )

        return response

    except Exception as error:
        print("WEBSITE DOWNLOAD ERROR:", repr(error))

        shutil.rmtree(
            folder,
            ignore_errors=True
        )

        return (
            "Не удалось скачать видео. "
            "Попробуйте другую публичную ссылку."
        ), 500


@app.route("/telegram-webhook", methods=["POST"])
def telegram_webhook():
    if not WEBHOOK_SECRET:
        return "Bot token missing", 503

    supplied = request.headers.get(
        "X-Telegram-Bot-Api-Secret-Token",
        ""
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


@app.route("/register-webhook", methods=["GET"])
def register_webhook():
    if not TOKEN or not BASE_URL:
        return "Bot token or Render URL missing", 500

    response = telegram_api(
        "setWebhook",
        {
            "url": f"{BASE_URL}/telegram-webhook",
            "secret_token": WEBHOOK_SECRET,
            "allowed_updates": json.dumps([
                "message",
                "pre_checkout_query"
            ])
        }
    )

    return response.text, response.status_code


@app.route("/health", methods=["GET"])
def health():
    return "OK", 200


if __name__ == "__main__":
    app.run(
        host="0.0.0.0",
        port=int(os.environ.get("PORT", 10000))
    )
