import asyncio
import logging
import sys
from aiogram import Bot, Dispatcher
from aiogram.types import BotCommand
from aiogram.enums import ParseMode
from aiogram.client.default import DefaultBotProperties

from config import BOT_TOKEN
from database.db import init_db
from handlers import common, packs, media

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    handlers=[logging.StreamHandler(sys.stdout)]
)
logger = logging.getLogger("sticker_bot")

async def set_commands(bot: Bot):
    commands = [
        BotCommand(command="start", description="Главное меню и статус"),
        BotCommand(command="packs", description="Управление стикерпаками"),
        BotCommand(command="newpack", description="Создать новый стикерпак"),
        BotCommand(command="newemoji", description="Создать новый эмоут-пак (100x100)"),
        BotCommand(command="emotes", description="Изолированный режим эмоут-билдера"),
        BotCommand(command="clone", description="Скопировать чужой пак в эмоуты"),
        BotCommand(command="converter", description="Конвертер MP4 ⇄ GIF"),
        BotCommand(command="settings", description="Настройки формы и эффектов"),
        BotCommand(command="help", description="Инструкция и возможности"),
    ]
    await bot.set_my_commands(commands)

async def main():
    if not BOT_TOKEN or BOT_TOKEN == "YOUR_TELEGRAM_BOT_TOKEN_HERE":
        logger.error(
            "ОШИБКА: Токен бота не указан!\n"
            "Пожалуйста, добавьте токен вашего бота в файл .env в формате:\n"
            "BOT_TOKEN=123456789:ABCdefGhIJKlmNoPQRsTUVwxyZ"
        )
        sys.exit(1)

    # Initialize SQLite database
    await init_db()
    logger.info("База данных успешно инициализирована.")

    # Pre-warm AI background removal session in background
    try:
        from services.image_processor import get_rembg_session
        asyncio.get_running_loop().run_in_executor(None, get_rembg_session)
    except Exception as rembg_err:
        logger.warning(f"Фоновая инициализация rembg: {rembg_err}")

    # Initialize Bot & Dispatcher
    bot = Bot(
        token=BOT_TOKEN,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML)
    )
    dp = Dispatcher()

    # Include routers in proper order
    dp.include_router(common.router)
    dp.include_router(packs.router)
    dp.include_router(media.router)

    # Set command list in Telegram UI
    bot_info = await bot.get_me()
    logger.info(f"Бот @{bot_info.username} успешно запущен и готов к работе!")
    await set_commands(bot)

    # Start long polling
    await dp.start_polling(bot, allowed_updates=dp.resolve_used_update_types())

if __name__ == "__main__":
    try:
        asyncio.run(main())
    except (KeyboardInterrupt, SystemExit):
        logger.info("Бот остановлен.")
