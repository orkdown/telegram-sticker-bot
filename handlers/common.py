from aiogram import Router, F
from aiogram.types import Message, CallbackQuery
from aiogram.filters import CommandStart, Command
from aiogram.fsm.context import FSMContext

from database import db
from keyboards.inline import get_main_menu_keyboard
from handlers.states import SettingsStates

router = Router()

SHAPES_CYCLE = ["fit", "square", "circle", "rounded", "heart"]

@router.message(CommandStart())
async def cmd_start(message: Message, state: FSMContext):
    await state.clear()
    user_id = message.from_user.id
    user_settings = await db.get_or_create_user(user_id)
    active_pack = await db.get_active_pack(user_id)
    
    text = (
        f"👋 **Привет, {message.from_user.first_name}!**\n\n"
        "Я превращаю любые медиафайлы в **стикеры Telegram**:\n"
        "• 📸 **Фото и картинки** (AVIF, JPG, PNG, WEBP, HEIC)\n"
        "• 📹 **Видео и GIF** (MP4, MOV, WEBM, GIF)\n"
        "• 🏷 **Чужие стикеры** — отправьте любой стикер, чтобы скопировать его в свой пак!\n\n"
        "🌟 **Единые паки:** фото, видео и гифки теперь живут в одном общем наборе!\n\n"
        "✨ **Возможности оформления:**\n"
        "— Формы: стандарт (fit), квадрат, круг, скругленные углы, сердечко\n"
        "— Автоматическое вырезание фона (AI)\n"
        "— Фирменная белая обводка и тень\n\n"
        "🚀 **Как начать:** просто отправь мне любое фото, видео, файл или стикер!"
    )
    
    await message.answer(
        text,
        reply_markup=get_main_menu_keyboard(user_settings, active_pack),
        parse_mode="Markdown"
    )


@router.message(Command("help"))
async def cmd_help(message: Message):
    text = (
        "📖 **Справка по использованию бота:**\n\n"
        "🔹 **Команды:**\n"
        "/start — Главное меню и статус\n"
        "/packs — Список ваших стикерпаков и управление\n"
        "/newpack — Создать новый стикерпак (512×512)\n"
        "/newemoji — Создать новый эмоут-пак (100×100)\n"
        "/emotes — Изолированный режим эмоут-билдера\n"
        "/clone — Скопировать любой пак в эмоут-пак\n"
        "/converter — Конвертер (MP4 ⇄ GIF без добавления в пак)\n"
        "/settings — Настройки формы, обводки и удаления фона\n"
        "/help — Эта справка\n\n"
        "🔹 **Как добавить стикер:**\n"
        "1. Отправьте боту любое изображение или видео/GIF.\n"
        "2. Бот автоматически обработает его согласно вашим настройкам и добавит в активный пак.\n"
        "3. Вы также можете переключать формы прямо в настройках.\n\n"
        "🔹 **Как удалить стикер:**\n"
        "Просто пришлите боту стикер из вашего набора, и бот предложит удалить его.\n\n"
        "⚠️ **Ограничения Telegram:**\n"
        "• Видеостикеры: длина до 3 секунд, размер до 256 КБ (бот сожмет и обрежет сам).\n"
        "• Фотостикеры: WebP, до 512x512, до 512 КБ (бот конвертирует автоматически).\n"
        "• Макс. размер входящего файла через Telegram Bot API — 20 МБ."
    )
    await message.answer(text, parse_mode="Markdown")


@router.message(Command("settings"))
async def cmd_settings(message: Message):
    user_id = message.from_user.id
    user_settings = await db.get_or_create_user(user_id)
    active_pack = await db.get_active_pack(user_id)
    
    await message.answer(
        "⚙️ **Настройки стикеров по умолчанию:**",
        reply_markup=get_main_menu_keyboard(user_settings, active_pack),
        parse_mode="Markdown"
    )


@router.callback_query(F.data == "menu:main")
async def cb_main_menu(call: CallbackQuery, state: FSMContext):
    await state.clear()
    user_id = call.from_user.id
    user_settings = await db.get_or_create_user(user_id)
    active_pack = await db.get_active_pack(user_id)
    
    await call.message.edit_text(
        "⚙️ **Главное меню и настройки:**",
        reply_markup=get_main_menu_keyboard(user_settings, active_pack),
        parse_mode="Markdown"
    )
    await call.answer()


@router.callback_query(F.data == "toggle:shape")
async def cb_toggle_shape(call: CallbackQuery):
    user_id = call.from_user.id
    user = await db.get_or_create_user(user_id)
    cur_shape = user.get("default_shape", "fit")
    
    try:
        idx = SHAPES_CYCLE.index(cur_shape)
        next_shape = SHAPES_CYCLE[(idx + 1) % len(SHAPES_CYCLE)]
    except ValueError:
        next_shape = "fit"
        
    await db.update_user_settings(user_id, default_shape=next_shape)
    user_settings = await db.get_or_create_user(user_id)
    active_pack = await db.get_active_pack(user_id)
    
    await call.message.edit_reply_markup(
        reply_markup=get_main_menu_keyboard(user_settings, active_pack)
    )
    await call.answer(f"Форма изменена на: {next_shape}")


@router.callback_query(F.data == "toggle:stroke")
async def cb_toggle_stroke(call: CallbackQuery):
    user_id = call.from_user.id
    user = await db.get_or_create_user(user_id)
    cur_stroke = user.get("add_stroke", 0)
    new_stroke = 0 if cur_stroke else 1
    
    await db.update_user_settings(user_id, add_stroke=new_stroke)
    user_settings = await db.get_or_create_user(user_id)
    active_pack = await db.get_active_pack(user_id)
    
    await call.message.edit_reply_markup(
        reply_markup=get_main_menu_keyboard(user_settings, active_pack)
    )
    status_text = "включена" if new_stroke else "выключена"
    await call.answer(f"Белая обводка {status_text}")


@router.callback_query(F.data == "toggle:rembg")
async def cb_toggle_rembg(call: CallbackQuery):
    user_id = call.from_user.id
    user = await db.get_or_create_user(user_id)
    cur_rembg = user.get("auto_rembg", 0)
    new_rembg = 0 if cur_rembg else 1
    
    await db.update_user_settings(user_id, auto_rembg=new_rembg)
    user_settings = await db.get_or_create_user(user_id)
    active_pack = await db.get_active_pack(user_id)
    
    await call.message.edit_reply_markup(
        reply_markup=get_main_menu_keyboard(user_settings, active_pack)
    )
    status_text = "включено" if new_rembg else "выключено"
    await call.answer(f"AI-удаление фона {status_text}")


@router.callback_query(F.data == "set:emoji")
async def cb_set_emoji(call: CallbackQuery, state: FSMContext):
    await state.set_state(SettingsStates.waiting_for_emoji)
    await call.message.answer(
        "Отправьте один эмодзи, который будет привязываться к стикерам по умолчанию (например: ⭐, 😎, 🔥):"
    )
    await call.answer()


@router.message(SettingsStates.waiting_for_emoji)
async def process_new_default_emoji(message: Message, state: FSMContext):
    text = message.text.strip() if message.text else ""
    if not text:
        await message.answer("Пожалуйста, отправьте текстовый эмодзи.")
        return
        
    emoji = text[:2] # take first emoji character
    await db.update_user_settings(message.from_user.id, default_emoji=emoji)
    await state.clear()
    
    user_settings = await db.get_or_create_user(message.from_user.id)
    active_pack = await db.get_active_pack(message.from_user.id)
    
    await message.answer(
        f"✅ Эмодзи по умолчанию сохранен: {emoji}",
        reply_markup=get_main_menu_keyboard(user_settings, active_pack)
    )


@router.callback_query(F.data == "tool:gif")
async def cb_tool_gif(call: CallbackQuery):
    from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton
    text = (
        "🎞 **Конвертер MP4 ⇄ GIF**\n\n"
        "Просто отправьте боту любое видео (MP4, MOV, WebM) или анимацию Telegram (GIF)!\n\n"
        "Бот предложит вам выбор:\n"
        "1️⃣ **В Telegram GIF** — зацикленное беззвучное видео, которое Telegram воспроизводит как живую анимацию.\n"
        "2️⃣ **В файл .GIF (скачать)** — настоящий классический `.gif` документ с цветовой палитрой palettegen. "
        "Его можно скачать на компьютер или телефон без автоматического превращения Telegram'ом в MP4!\n"
        "3️⃣ **В стикерпак** — превратить видео в видеостикер WebM VP9.\n\n"
        "👉 Отправьте видео или GIF прямо в этот чат!"
    )
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="« Главное меню", callback_data="menu:main")]
    ])
    await call.message.edit_text(text, reply_markup=kb, parse_mode="Markdown")
    await call.answer()

