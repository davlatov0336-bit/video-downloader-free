import os
import logging
from dotenv import load_dotenv
from telegram import Update
from telegram.ext import Application, CommandHandler, MessageHandler, ContextTypes, filters
from app import inspect_link

load_dotenv()
TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
logging.basicConfig(level=logging.INFO)

WELCOME = (
    "Привет! Это Video Downloader Free.\n\n"
    "Отправьте ссылку YouTube, Instagram или TikTok — я определю платформу "
    "и подскажу безопасный способ сохранения.\n\n"
    "Скачивайте и распространяйте только материалы, на которые у вас есть права."
)

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(WELCOME)

async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text("Отправьте ссылку на YouTube, Instagram или TikTok.")

async def handle_link(update: Update, context: ContextTypes.DEFAULT_TYPE):
    result = inspect_link(update.message.text)
    if not result["ok"]:
        await update.message.reply_text(result["message"])
        return
    await update.message.reply_text(
        f"Платформа: {result['platform']}\n\n{result['message']}"
    )

def main():
    if not TOKEN:
        raise RuntimeError("Добавьте TELEGRAM_BOT_TOKEN в переменные окружения.")
    application = Application.builder().token(TOKEN).build()
    application.add_handler(CommandHandler("start", start))
    application.add_handler(CommandHandler("help", help_command))
    application.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_link))
    application.run_polling()

if __name__ == "__main__":
    main()
