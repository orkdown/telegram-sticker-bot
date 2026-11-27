import re
from typing import Optional, List, Dict, Any
from aiogram import Router, F, Bot
from aiogram.types import Message, CallbackQuery
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext

from database import db
from keyboards.inline import (
    get_packs_keyboard,
    get_pack_details_keyboard,
    get_delete_confirm_keyboard,
    get_pack_stickers_browser_keyboard,
    get_own_sticker_keyboard
)
from handlers.states import PackStates
from services.sticker_service import (
    generate_pack_name,
    set_pack_title,
    delete_sticker_pack,
    get_pack_details
)

router = Router()


def format_pack_type_label(pack: Dict[str, Any]) -> str:
    if pack.get("sticker_type") == "custom_emoji":
        return "😀 Эмоут-пак (100×100, фото + видео)"
    return "🌟 Универсальный стикерпак (512×512, фото + видео)" if pack.get("sticker_format") == "video" else "🖼 Фото-стикерпак (512×512, WebP)"

@router.message(Command("cancel"))
async def cmd_cancel(message: Message, state: FSMContext):
    await state.clear()
    await message.answer("Действие отменено.")


@router.message(Command("packs"))
async def cmd_packs(message: Message, state: FSMContext):
    await state.clear()
    user_id = message.from_user.id
    user = await db.get_or_create_user(user_id)
    packs = await db.get_user_packs(user_id)
    active_pack_id = user.get("active_pack_id")
    
    if not packs:
        text = "📁 У вас пока нет созданных стикерпаков.\nНажмите кнопку ниже, чтобы создать свой первый пак!"
    else:
        text = "📁 **Ваши стикерпаки:**\nВыберите пак для управления или создайте новый:"
        
    await message.answer(
        text,
        reply_markup=get_packs_keyboard(packs, active_pack_id),
        parse_mode="Markdown"
    )


@router.callback_query(F.data == "menu:packs")
async def cb_packs_menu(call: CallbackQuery, state: FSMContext):
    await state.clear()
    user_id = call.from_user.id
    user = await db.get_or_create_user(user_id)
    packs = await db.get_user_packs(user_id)
    active_pack_id = user.get("active_pack_id")
    
    if not packs:
        text = "📁 У вас пока нет созданных стикерпаков.\nНажмите кнопку ниже, чтобы создать свой первый пак!"
    else:
        text = "📁 **Ваши стикерпаки:**\nВыберите пак для управления или создайте новый:"
        
    await call.message.edit_text(
        text,
        reply_markup=get_packs_keyboard(packs, active_pack_id),
        parse_mode="Markdown"
    )
    await call.answer()


@router.callback_query(F.data.startswith("pack:view:"))
async def cb_view_pack(call: CallbackQuery):
    pack_id = int(call.data.split(":")[2])
    pack = await db.get_pack(pack_id)
    
    if not pack:
        await call.answer("Пак не найден.", show_alert=True)
        return
        
    user_id = call.from_user.id
    user = await db.get_or_create_user(user_id)
    is_active = user.get("active_pack_id") == pack_id
    count = await db.get_pack_stickers_count(pack_id)
    
    fmt_icon = format_pack_type_label(pack)
    status_str = "✅ **(Активен)**" if is_active else "Не активен"
    
    text = (
        f"📦 **Пак:** {pack['title']}\n"
        f"• Тип: {fmt_icon}\n"
        f"• Элементов в базе: {count}\n"
        f"• Статус: {status_str}\n"
        f"• Ссылка: `https://t.me/addstickers/{pack['name']}`"
    )
    
    await call.message.edit_text(
        text,
        reply_markup=get_pack_details_keyboard(pack, is_active),
        parse_mode="Markdown"
    )
    await call.answer()


@router.callback_query(F.data.startswith("pack:activate:"))
async def cb_activate_pack(call: CallbackQuery):
    pack_id = int(call.data.split(":")[2])
    pack = await db.get_pack(pack_id)
    if not pack:
        await call.answer("Пак не найден.", show_alert=True)
        return
        
    await db.update_user_settings(call.from_user.id, active_pack_id=pack_id)
    await call.answer(f"Пак '{pack['title']}' теперь активен!")
    
    count = await db.get_pack_stickers_count(pack_id)
    fmt_icon = format_pack_type_label(pack)
    text = (
        f"📦 **Пак:** {pack['title']}\n"
        f"• Тип: {fmt_icon}\n"
        f"• Элементов в базе: {count}\n"
        f"• Статус: ✅ **(Активен)**\n"
        f"• Ссылка: `https://t.me/addstickers/{pack['name']}`"
    )
    await call.message.edit_text(
        text,
        reply_markup=get_pack_details_keyboard(pack, True),
        parse_mode="Markdown"
    )


@router.callback_query(F.data.startswith("pack:rename:"))
async def cb_rename_pack(call: CallbackQuery, state: FSMContext):
    pack_id = int(call.data.split(":")[2])
    pack = await db.get_pack(pack_id)
    if not pack:
        await call.answer("Пак не найден.", show_alert=True)
        return
        
    await state.set_state(PackStates.waiting_for_new_title)
    await state.update_data(rename_pack_id=pack_id, pack_name=pack["name"])
    
    await call.message.answer(
        f"Введите новое название для пака «{pack['title']}» (или /cancel для отмены):"
    )
    await call.answer()


@router.message(PackStates.waiting_for_new_title, F.text)
async def process_new_pack_title(message: Message, state: FSMContext, bot: Bot):
    new_title = message.text.strip()
    if not new_title or len(new_title) > 64:
        await message.answer("Название должно быть длиной от 1 до 64 символов. Попробуйте еще раз:")
        return
        
    data = await state.get_data()
    pack_id = data.get("rename_pack_id")
    pack_name = data.get("pack_name")
    
    success, err = await set_pack_title(bot, pack_name, new_title)
    if success:
        await db.update_pack_title(pack_id, new_title)
        await state.clear()
        await message.answer(f"✅ Название пака успешно изменено на: **{new_title}**", parse_mode="Markdown")
    else:
        await message.answer(f"❌ Ошибка Telegram при изменении названия: {err}")


@router.callback_query(F.data.startswith("pack:delete:"))
async def cb_confirm_delete(call: CallbackQuery):
    pack_id = int(call.data.split(":")[2])
    pack = await db.get_pack(pack_id)
    if not pack:
        await call.answer("Пак не найден.", show_alert=True)
        return
        
    text = (
        f"⚠️ **Вы уверены, что хотите удалить пак «{pack['title']}»?**\n"
        "Стикерпак будет безвозвратно удален из Telegram!"
    )
    await call.message.edit_text(
        text,
        reply_markup=get_delete_confirm_keyboard(pack_id),
        parse_mode="Markdown"
    )
    await call.answer()


@router.callback_query(F.data.startswith("pack:confirm_delete:"))
async def cb_delete_pack_confirmed(call: CallbackQuery, bot: Bot):
    pack_id = int(call.data.split(":")[2])
    pack = await db.get_pack(pack_id)
    if not pack:
        await call.answer("Пак уже удален.", show_alert=True)
        return
        
    # Delete from Telegram
    await delete_sticker_pack(bot, pack["name"])
    await db.delete_pack(pack_id)
    
    user = await db.get_or_create_user(call.from_user.id)
    if user.get("active_pack_id") == pack_id:
        remaining = await db.get_user_packs(call.from_user.id)
        next_active = remaining[0]["id"] if remaining else None
        await db.update_user_settings(call.from_user.id, active_pack_id=next_active)
        
    await call.answer("Стикерпак удален!")
    
    packs = await db.get_user_packs(call.from_user.id)
    active_pack_id = (await db.get_or_create_user(call.from_user.id)).get("active_pack_id")
    await call.message.edit_text(
        f"🗑 Стикерпак «{pack['title']}» был успешно удален.",
        reply_markup=get_packs_keyboard(packs, active_pack_id)
    )


@router.message(Command("newpack"))
async def cmd_new_pack(message: Message, state: FSMContext):
    # Default to unified (video format which accepts both photo & video)
    await state.set_state(PackStates.waiting_for_pack_title)
    await state.update_data(new_pack_format="video", new_pack_type="regular")
    await message.answer(
        "✏️ Введите название для нового единого стикерпака (например: *Мои стикеры*):",
        parse_mode="Markdown"
    )


@router.message(Command("newemoji"))
async def cmd_new_emoji(message: Message, state: FSMContext):
    await state.set_state(PackStates.waiting_for_pack_title)
    await state.update_data(new_pack_format="video", new_pack_type="custom_emoji")
    await message.answer(
        "😀 Введите название для нового **эмоут-пака (100×100)** (например: *Мои эмоуты*):",
        parse_mode="Markdown"
    )


@router.callback_query(F.data.startswith("pack:new_emoji:"))
async def cb_start_new_emoji_pack(call: CallbackQuery, state: FSMContext):
    fmt = call.data.split(":")[2]
    await state.set_state(PackStates.waiting_for_pack_title)
    await state.update_data(new_pack_format=fmt, new_pack_type="custom_emoji")
    await call.message.answer(
        "😀 Введите название для нового **эмоут-пака (100×100)** (например: *Twitch Эмоуты*):",
        parse_mode="Markdown"
    )
    await call.answer()


@router.callback_query(F.data.startswith("pack:new:"))
async def cb_start_new_pack(call: CallbackQuery, state: FSMContext):
    fmt = call.data.split(":")[2] # "video" (unified) or "static"
    fmt_title = "единого пака (фото + видео)" if fmt == "video" else "пака только для фото (WebP)"
    
    await state.set_state(PackStates.waiting_for_pack_title)
    await state.update_data(new_pack_format=fmt, new_pack_type="regular")
    
    await call.message.answer(
        f"✏️ Введите название для нового {fmt_title} (например: *Мои стикеры*):",
        parse_mode="Markdown"
    )
    await call.answer()


@router.message(PackStates.waiting_for_pack_title, F.text)
async def process_new_pack_creation(message: Message, state: FSMContext):
    title = message.text.strip()
    if not title or len(title) > 64:
        await message.answer("Название должно быть от 1 до 64 символов. Попробуйте еще раз:")
        return
        
    data = await state.get_data()
    fmt = data.get("new_pack_format", "video")
    pack_type = data.get("new_pack_type", "regular")
    
    # Transition to waiting_for_first_media so media handlers can process it cleanly!
    await state.set_state(PackStates.waiting_for_first_media)
    await state.update_data(
        pending_pack_title=title,
        pending_pack_format=fmt,
        pending_pack_type=pack_type
    )
    
    if pack_type == "custom_emoji":
        await message.answer(
            f"😀 Название эмоут-пака «**{title}**» принято!\n\n"
            "По правилам Telegram, при создании эмоут-пака в него нужно сразу загрузить первый эмоут (100×100).\n\n"
            "👉 **Отправьте мне картинку, GIF, видео или .ZIP архив с эмоутами прямо сейчас!**",
            parse_mode="Markdown"
        )
        return

    fmt_desc = "любое фото, видео, GIF или стикер" if fmt == "video" else "любое фото, картинку или AVIF"
    await message.answer(
        f"🎉 Название «**{title}**» принято!\n\n"
        f"По правилам Telegram, при создании набора в него нужно сразу загрузить первый стикер.\n\n"
        f"👉 **Отправьте мне {fmt_desc} прямо сейчас**, и я сразу создам этот пак!",
        parse_mode="Markdown"
    )


@router.callback_query(F.data.startswith("pack:add_stickers:"))
async def cb_pack_add_stickers(call: CallbackQuery):
    pack_id = int(call.data.split(":")[2])
    pack = await db.get_pack(pack_id)
    if not pack:
        await call.answer("Пак не найден.", show_alert=True)
        return
        
    await db.update_user_settings(call.from_user.id, active_pack_id=pack_id)
    fmt_icon = format_pack_type_label(pack)
    
    text = (
        f"📥 **Пак «{pack['title']}» выбран для добавления!**\n\n"
        f"• Тип: {fmt_icon}\n"
        f"• Статус: ✅ **Активен**\n\n"
        "Теперь любые материалы, которые вы отправляете боту, будут добавляться в этот пак:\n"
        "• 📸 Фотографии и картинки (AVIF, JPG, PNG, WEBP, HEIC)\n"
        "• 📹 Видео (MP4, MOV, WEBM) и GIF-анимации\n"
        "• 📦 Альбомы (до 10 файлов разом) и **`.zip` архивы с эмоутами/картинками**\n"
        "• 🎭 Другие стикеры (для копирования в ваш пак)\n\n"
        "👉 **Отправьте файл, архив или альбом прямо сейчас!**"
    )
    await call.message.edit_text(
        text,
        reply_markup=get_pack_details_keyboard(pack, is_active=True),
        parse_mode="Markdown"
    )
    await call.answer("Пак выбран для добавления!")


@router.callback_query(F.data.startswith("pack:browse:"))
async def cb_pack_browse_stickers(call: CallbackQuery, bot: Bot):
    parts = call.data.split(":")
    pack_id = int(parts[2])
    page = int(parts[3])
    
    pack = await db.get_pack(pack_id)
    if not pack:
        await call.answer("Пак не найден.", show_alert=True)
        return
        
    set_details = await get_pack_details(bot, pack["name"])
    if not set_details or not set_details.stickers:
        await call.answer("В этом паке пока нет стикеров.", show_alert=True)
        return
        
    stickers = set_details.stickers
    total = len(stickers)
    per_page = 6
    
    start_idx = page * per_page
    end_idx = min(start_idx + per_page, total)
    slice_stk = stickers[start_idx:end_idx]
    
    kb = get_pack_stickers_browser_keyboard(
        pack_id=pack_id,
        total_count=total,
        page=page,
        per_page=per_page,
        stickers_slice=slice_stk
    )
    
    text = (
        f"📋 **Стикеры пака «{pack['title']}»** (всего: {total})\n\n"
        "Нажмите на нужный стикер в списке ниже, чтобы открыть его меню:\n"
        "• ✏️ **Изменить эмодзи**\n"
        "• ⭐️ **Сделать обложкой пака**\n"
        "• 🎨 **Переделать форму** (круг, квадрат, сердечко и т.д.)\n"
        "• 🗑 **Удалить стикер из набора**\n\n"
        "💡 *Также вы можете в любой момент просто отправить нужный стикер из набора в этот чат.*"
    )
    
    await call.message.edit_text(text, reply_markup=kb, parse_mode="Markdown")
    await call.answer()


@router.callback_query(F.data.startswith("pack:manage_stk:"))
async def cb_pack_manage_sticker(call: CallbackQuery, bot: Bot):
    parts = call.data.split(":")
    pack_id = int(parts[2])
    idx = int(parts[3])
    
    pack = await db.get_pack(pack_id)
    if not pack:
        await call.answer("Пак не найден.", show_alert=True)
        return
        
    set_details = await get_pack_details(bot, pack["name"])
    if not set_details or not set_details.stickers or idx >= len(set_details.stickers):
        await call.answer("Стикер не найден.", show_alert=True)
        return
        
    stk = set_details.stickers[idx]
    is_cover = "⭐️ Обложка набора" if idx == 0 else f"Стикер #{idx + 1}"
    
    caption = (
        f"🏷 **{is_cover}** из пака «{pack['title']}»\n"
        f"Привязанный эмодзи: {stk.emoji or '—'}\n\n"
        "Что вы хотите сделать с этим стикером?"
    )
    
    await bot.send_sticker(
        chat_id=call.message.chat.id,
        sticker=stk.file_id,
        reply_markup=get_own_sticker_keyboard(
            stk.file_id,
            file_unique_id=stk.file_unique_id,
            set_name=pack["name"]
        )
    )
    await call.answer("Стикер открыт!")


@router.callback_query(F.data == "pack:noop")
async def cb_pack_noop(call: CallbackQuery):
    await call.answer()


@router.message(Command("clone"))
async def cmd_clone_pack(message: Message, state: FSMContext):
    await state.set_state(PackStates.waiting_for_clone_pack)
    await message.answer(
        "📋 **Копирование чужого (или своего) пака в Эмоут-пак (100×100)**\n\n"
        "Отправьте мне:\n"
        "• **Любой стикер/эмоут** из нужного набора, ИЛИ\n"
        "• **Ссылку** вида `https://t.me/addstickers/...` или `https://t.me/addemoji/...`\n\n"
        "Бот полностью скопирует набор в ваш новый эмоут-пак, и вы сможете сразу редактировать его!\n"
        "Для отмены нажмите /cancel.",
        parse_mode="Markdown"
    )


@router.callback_query(F.data == "pack:clone_prompt")
async def cb_clone_pack_prompt(call: CallbackQuery, state: FSMContext):
    await state.set_state(PackStates.waiting_for_clone_pack)
    await call.message.answer(
        "📋 **Копирование набора в Эмоут-пак (100×100)**\n\n"
        "Отправьте мне **любой стикер** из нужного пака или **ссылку** (`https://t.me/addstickers/...` / `https://t.me/addemoji/...`).\n"
        "Для отмены нажмите /cancel.",
        parse_mode="Markdown"
    )
    await call.answer()


@router.message(PackStates.waiting_for_clone_pack, F.sticker)
async def process_clone_pack_by_sticker(message: Message, state: FSMContext, bot: Bot):
    stk = message.sticker
    if not stk.set_name:
        await message.answer("⚠️ Этот стикер не привязан к набору. Отправьте стикер из пака или ссылку:")
        return
    await state.clear()
    status_msg = await message.answer("⏳ Загружаю исходный набор...")
    from handlers.media import clone_entire_sticker_set
    await clone_entire_sticker_set(
        bot=bot,
        status_msg=status_msg,
        user_id=message.from_user.id,
        first_name=message.from_user.first_name or "User",
        source_set_name=stk.set_name,
        target_type="custom_emoji"
    )


@router.message(PackStates.waiting_for_clone_pack, F.text)
async def process_clone_pack_by_text(message: Message, state: FSMContext, bot: Bot):
    text = message.text.strip()
    if text.startswith("/cancel"):
        await state.clear()
        await message.answer("Копирование отменено.")
        return

    m = re.search(r'(?:https?://t\.me/(?:addstickers|addemoji)/)?([a-zA-Z0-9_]+)', text)
    if not m:
        await message.answer("⚠️ Не удалось распознать имя пака. Отправьте ссылку или /cancel:")
        return

    pack_name = m.group(1)
    await state.clear()
    status_msg = await message.answer(f"⏳ Загружаю набор `{pack_name}`...", parse_mode="Markdown")
    from handlers.media import clone_entire_sticker_set
    await clone_entire_sticker_set(
        bot=bot,
        status_msg=status_msg,
        user_id=message.from_user.id,
        first_name=message.from_user.first_name or "User",
        source_set_name=pack_name,
        target_type="custom_emoji"
    )


@router.callback_query(F.data == "pack:import")
async def cb_pack_import(call: CallbackQuery, state: FSMContext):
    await state.set_state(PackStates.waiting_for_import_pack)
    text = (
        "📥 **Подключение существующего стикерпака**\n\n"
        "Отправьте мне прямо в чат:\n"
        "• **Любой стикер** из вашего стикерпака (созданного этим ботом), ИЛИ\n"
        "• **Ссылку** на стикерпак (например: `https://t.me/addstickers/...`), ИЛИ\n"
        "• **Короткое системное имя** пака.\n\n"
        "Бот подключит его, добавит в список `/packs` и сделает активным для добавления и редактирования стикеров!\n"
        "Для отмены отправьте /cancel."
    )
    await call.message.answer(text, parse_mode="Markdown")
    await call.answer()


@router.message(PackStates.waiting_for_import_pack, F.sticker)
async def process_import_pack_by_sticker(message: Message, state: FSMContext, bot: Bot):
    stk = message.sticker
    if not stk.set_name:
        await message.answer("⚠️ Этот стикер не принадлежит ни к какому набору. Отправьте стикер из набора:")
        return
    await import_pack_by_name(message, stk.set_name, state, bot)


@router.message(PackStates.waiting_for_import_pack, F.text)
async def process_import_pack_by_text(message: Message, state: FSMContext, bot: Bot):
    text = message.text.strip()
    if text.startswith("/cancel"):
        await state.clear()
        await message.answer("Подключение отменено.")
        return
        
    m = re.search(r'(?:https?://t\.me/addstickers/)?([a-zA-Z0-9_]+)', text)
    if not m:
        await message.answer("⚠️ Не удалось распознать имя стикерпака. Попробуйте еще раз или /cancel:")
        return
        
    pack_name = m.group(1)
    await import_pack_by_name(message, pack_name, state, bot)


async def import_pack_by_name(message: Message, pack_name: str, state: FSMContext, bot: Bot):
    bot_info = await bot.get_me()
    try:
        set_details = await bot.get_sticker_set(name=pack_name)
    except Exception as e:
        await message.answer(f"❌ Не удалось найти стикерпак в Telegram: {e}")
        return
        
    if not pack_name.endswith(f"_by_{bot_info.username}"):
        await message.answer(
            f"⚠️ Стикерпак «{set_details.title}» был создан другим ботом.\n"
            f"По правилам безопасности Telegram Bot API, добавлять и редактировать стикеры "
            f"может только тот бот, в котором этот набор был создан (@{bot_info.username})."
        )
        return
        
    is_video = any(s.is_video for s in set_details.stickers) if set_details.stickers else True
    fmt = "video" if is_video else "static"
    sticker_type = getattr(set_details, "sticker_type", "regular") or "regular"
    
    pack = await db.get_pack_by_name(pack_name)
    if not pack:
        pack_id = await db.create_pack(
            message.from_user.id,
            pack_name,
            set_details.title,
            fmt,
            sticker_type=sticker_type
        )
        pack = await db.get_pack(pack_id)
    else:
        pack_id = pack["id"]
        await db.update_user_settings(message.from_user.id, active_pack_id=pack_id)
        
    # Sync stickers count
    if set_details.stickers:
        for s in set_details.stickers:
            await db.add_sticker_record(pack_id, message.from_user.id, s.file_id, s.file_unique_id, s.emoji or "⭐")
            
    await state.clear()
    count = len(set_details.stickers)
    await message.answer(
        f"✅ **Стикерпак «{set_details.title}» успешно подключен!**\n\n"
        f"• Стикеров в наборе: {count}\n"
        f"• Статус: ✅ **Активен для добавления**\n\n"
        f"Теперь вы можете отправлять новые фото, видео и гифки, или управлять существующими стикерами через /packs.",
        reply_markup=get_pack_details_keyboard(pack, is_active=True),
        parse_mode="Markdown"
    )
