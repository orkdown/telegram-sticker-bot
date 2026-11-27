from __future__ import annotations
import os
import re
import uuid
import asyncio
from pathlib import Path
from typing import Optional, Tuple, List, Dict, Any
from PIL import Image

from aiogram import Router, F, Bot
from aiogram.filters import Command
from aiogram.types import Message, CallbackQuery, FSInputFile, InlineKeyboardMarkup, InlineKeyboardButton
from aiogram.fsm.context import FSMContext

from config import TEMP_DIR, MAX_FILE_SIZE_BYTES, SUBPROCESS_KWARGS
from database import db
from handlers.states import PackStates, StickerEditStates, ConverterStates, EmoteBuilderStates
from services.image_processor import process_image
from services.video_processor import process_video, convert_image_to_webm_sticker
from services.gif_converter import convert_to_telegram_animation, convert_to_real_gif_file
from services.emoji_detector import detect_relevant_emoji
from services.zip_importer import extract_media_from_zip
from services.action_cache import store_action, get_action
from services.sticker_service import (
    generate_pack_name,
    create_new_sticker_pack,
    add_sticker_to_pack,
    delete_sticker_from_pack,
    set_sticker_emojis,
    set_sticker_cover_position,
    get_pack_details
)
from keyboards.inline import (
    get_own_sticker_keyboard,
    get_restyle_shape_keyboard,
    get_external_sticker_keyboard,
    get_undo_keyboard,
    get_video_options_keyboard,
    get_pack_details_keyboard
)

router = Router()

SUPPORTED_IMAGE_EXTENSIONS = [
    ".png", ".jpg", ".jpeg", ".webp", ".avif", ".avifs", ".heic", ".bmp", ".tiff", ".tif"
]
SUPPORTED_VIDEO_EXTENSIONS = [
    ".mp4", ".mov", ".webm", ".gif", ".avi", ".mkv"
]

_media_groups: Dict[str, List[Message]] = {}
_media_group_tasks: Dict[str, asyncio.Task] = {}

def extract_emoji_from_text(text: Optional[str]) -> Optional[str]:
    """Finds first emoji in text/caption if present."""
    if not text:
        return None
    for char in text.strip():
        if ord(char) > 1000 and not char.isalnum():
            return char
    return None


def parse_timecode(text: Optional[str]) -> float:
    """Parses video start time from caption (e.g. '0:05', '1:20', '15s', '10.5сек')."""
    if not text:
        return 0.0
    text = text.strip()
    m = re.search(r'\b(?:(\d{1,2}):)?(\d{1,2}):(\d{2})\b', text)
    if m:
        if m.group(1):
            return float(int(m.group(1))*3600 + int(m.group(2))*60 + int(m.group(3)))
        return float(int(m.group(2))*60 + int(m.group(3)))
    m = re.search(r'\b(\d+(?:\.\d+)?)\s*(?:s|сек|sec)\b', text, re.IGNORECASE)
    if m:
        return float(m.group(1))
    return 0.0


def check_is_animated_media(file_path: str) -> bool:
    """Checks if an image file (e.g. AVIF, WebP, GIF) contains >1 frame."""
    try:
        from PIL import Image
        with Image.open(file_path) as img:
            if getattr(img, "is_animated", False) or getattr(img, "n_frames", 1) > 1:
                return True
    except Exception:
        pass
        
    try:
        import subprocess
        out = subprocess.check_output(
            ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=nb_read_frames", "-count_frames", "-of", "csv=p=0", file_path],
            timeout=4,
            **SUBPROCESS_KWARGS
        ).decode().strip()
        if out.isdigit() and int(out) > 1:
            return True
    except Exception:
        pass
        
    return False


def get_next_pack_title(title: str) -> str:
    """
    Given 'My Pack', returns 'My Pack #2'.
    Given 'My Pack #2', returns 'My Pack #3'.
    """
    m = re.search(r'^(.*?)(?:\s+#?(\d+))?$', title.strip())
    if m:
        base = m.group(1).strip()
        num_str = m.group(2)
        if num_str and num_str.isdigit():
            next_num = int(num_str) + 1
            return f"{base} #{next_num}"
        else:
            return f"{base} #2"
    return f"{title} #2"


async def auto_create_overflow_pack(
    bot: Bot,
    user_id: int,
    bot_username: str,
    old_pack: Dict[str, Any],
    file_path: str,
    chosen_emoji: str
) -> Tuple[bool, str, Optional[Dict[str, Any]]]:
    new_title = get_next_pack_title(old_pack["title"])
    new_pack_name = generate_pack_name(bot_username, user_id, new_title)
    pack_format = old_pack["sticker_format"]
    pack_type = old_pack.get("sticker_type", "regular") or "regular"
    
    success, err = await create_new_sticker_pack(
        bot=bot,
        user_id=user_id,
        pack_name=new_pack_name,
        title=new_title,
        sticker_format=pack_format,
        file_path=file_path,
        emoji=chosen_emoji,
        sticker_type=pack_type
    )
    if not success:
        return False, f"Ошибка авто-создания нового набора: {err}", None
        
    new_pack_id = await db.create_pack(
        user_id, new_pack_name, new_title, pack_format, sticker_type=pack_type
    )
    await db.update_user_settings(user_id, active_pack_id=new_pack_id)
    new_pack = await db.get_pack(new_pack_id)
    return True, new_title, new_pack


async def process_and_add_to_pack(
    bot: Bot,
    user_id: int,
    first_name: str,
    raw_input_path: str,
    media_kind: str,
    chosen_emoji: str,
    shape: str,
    rembg: bool,
    stroke: bool,
    status_msg: Optional[Message],
    state: FSMContext,
    start_time: float = 0.0
) -> Tuple[bool, str, Optional[str], Optional[str], Optional[str]]:
    bot_info = await bot.get_me()
    bot_username = bot_info.username
    
    unique_key = f"{user_id}_{uuid.uuid4().hex[:8]}"
    temp_img_out = str(TEMP_DIR / f"img_{unique_key}.png")
    final_output_path = ""
    
    state_data = await state.get_data()
    pending_title = state_data.get("pending_pack_title")
    pending_format = state_data.get("pending_pack_format", "video")
    pending_type = state_data.get("pending_pack_type", "regular")
    
    if pending_title:
        pack_format = pending_format
        pack_type = pending_type
        pack_name = generate_pack_name(bot_username, user_id, pending_title)
        pack_title = pending_title
        is_new_pack = True
    else:
        active_pack = await db.get_active_pack(user_id)
        if not active_pack:
            pack_format = "video"
            pack_type = "regular"
            pack_title = f"{first_name} Стикерпак #1"
            pack_name = generate_pack_name(bot_username, user_id, pack_title)
            is_new_pack = True
        else:
            pack_format = active_pack["sticker_format"]
            pack_type = active_pack.get("sticker_type", "regular") or "regular"
            pack_name = active_pack["name"]
            pack_title = active_pack["title"]
            is_new_pack = False

    is_emoji_pack = (pack_type == "custom_emoji")
    target_size = 100 if is_emoji_pack else 512
    item_label = "эмоут (100×100)" if is_emoji_pack else "стикер"
            
    if pack_format == "static" and media_kind == "video":
        return False, (
            "⚠️ Активный пак является только фото-паком (WebP).\n"
            "Видео, GIF и анимированный AVIF нельзя добавить в фото-пак.\n"
            "Создайте или активируйте **Единый пак (фото + видео)** через меню /packs!"
        ), None, None, None

    loop = asyncio.get_running_loop()
    
    if pack_format == "video":
        final_output_path = str(TEMP_DIR / f"stk_{unique_key}.webm")
        if media_kind == "image":
            if status_msg:
                await status_msg.edit_text(f"🎨 Обрабатываю изображение и создаю {item_label}...")
            await loop.run_in_executor(
                None,
                process_image,
                raw_input_path,
                temp_img_out,
                shape,
                rembg,
                stroke,
                "PNG",
                target_size,
                is_emoji_pack
            )
            await convert_image_to_webm_sticker(temp_img_out, final_output_path)
            if os.path.exists(temp_img_out):
                try: os.remove(temp_img_out)
                except Exception: pass
        else:
            timecode_info = f" с {start_time}с" if start_time > 0 else ""
            if status_msg:
                await status_msg.edit_text(f"🎬 Кодирую {item_label}{timecode_info} в WebM VP9...")
            await process_video(
                input_path=raw_input_path,
                output_path=final_output_path,
                shape=shape,
                start_time=start_time,
                target_size=target_size,
                exact_square=is_emoji_pack
            )
    else:
        final_output_path = str(TEMP_DIR / f"stk_{unique_key}.webp")
        if status_msg:
            await status_msg.edit_text(f"🎨 Применяю форму и конвертирую {item_label} в WebP...")
        await loop.run_in_executor(
            None,
            process_image,
            raw_input_path,
            final_output_path,
            shape,
            rembg,
            stroke,
            "WEBP",
            target_size,
            is_emoji_pack
        )
        
    try:
        pack_overflow_note = ""
        if is_new_pack:
            success, err = await create_new_sticker_pack(
                bot=bot,
                user_id=user_id,
                pack_name=pack_name,
                title=pack_title,
                sticker_format=pack_format,
                file_path=final_output_path,
                emoji=chosen_emoji,
                sticker_type=pack_type
            )
            if not success:
                return False, f"Ошибка создания пака в Telegram: {err}", None, None, None
                
            pack_id = await db.create_pack(
                user_id, pack_name, pack_title, pack_format, sticker_type=pack_type
            )
            curr_fsm = await state.get_state()
            await state.update_data(pending_pack_title=None, pending_pack_format=None, pending_pack_type=None)
            if curr_fsm == PackStates.waiting_for_first_media.state:
                await state.clear()
            pack_record = await db.get_pack(pack_id)
        else:
            # Check if active pack has reached Telegram limit (200 for custom_emoji, 120 for regular)
            max_limit = 200 if is_emoji_pack else 120
            count_now = await db.get_pack_stickers_count(active_pack["id"])
            if count_now >= max_limit:
                ok_new, new_title_res, new_pack_record = await auto_create_overflow_pack(
                    bot=bot,
                    user_id=user_id,
                    bot_username=bot_username,
                    old_pack=active_pack,
                    file_path=final_output_path,
                    chosen_emoji=chosen_emoji
                )
                if not ok_new:
                    return False, new_title_res, None, None, None
                pack_overflow_note = (
                    f"📦 Предыдущий пак «{active_pack['title']}» заполнен ({max_limit}/{max_limit})!\n"
                    f"✨ Автоматически создан и активирован новый пак: **{new_title_res}**\n\n"
                )
                pack_record = new_pack_record
                pack_name = pack_record["name"]
                pack_title = pack_record["title"]
            else:
                success, err = await add_sticker_to_pack(
                    bot=bot,
                    user_id=user_id,
                    pack_name=pack_name,
                    sticker_format=pack_format,
                    file_path=final_output_path,
                    emoji=chosen_emoji
                )
                if not success:
                    # Check if Telegram rejected because set is full
                    if err and any(term in str(err).lower() for term in ["stickers_too_much", "too much", "maximum", "limit"]):
                        ok_new, new_title_res, new_pack_record = await auto_create_overflow_pack(
                            bot=bot,
                            user_id=user_id,
                            bot_username=bot_username,
                            old_pack=active_pack,
                            file_path=final_output_path,
                            chosen_emoji=chosen_emoji
                        )
                        if not ok_new:
                            return False, new_title_res, None, None, None
                        pack_overflow_note = (
                            f"📦 Предыдущий пак «{active_pack['title']}» заполнен!\n"
                            f"✨ Автоматически создан и активирован новый пак: **{new_title_res}**\n\n"
                        )
                        pack_record = new_pack_record
                        pack_name = pack_record["name"]
                        pack_title = pack_record["title"]
                    else:
                        return False, f"Ошибка Telegram: {err}", None, None, None
                else:
                    pack_record = active_pack
            
        await db.add_sticker_record(
            pack_id=pack_record["id"],
            user_id=user_id,
            file_id=unique_key,
            file_unique_id=unique_key,
            emoji=chosen_emoji
        )
        
        # Safe fetch newly added sticker's file_id and unique_id for Undo button
        new_sticker_id = None
        new_unique_id = None
        set_details = await get_pack_details(bot, pack_name)
        if set_details and set_details.stickers:
            new_sticker_id = set_details.stickers[-1].file_id
            new_unique_id = set_details.stickers[-1].file_unique_id
            
        count = await db.get_pack_stickers_count(pack_record["id"])
        pack_url = f"https://t.me/addstickers/{pack_name}"
        
        shape_names = {
            "fit": "Стандарт / Исходная",
            "square": "Квадрат",
            "circle": "Круг",
            "rounded": "Скругление",
            "heart": "Сердечко"
        }
        
        effects = []
        if shape != "fit":
            effects.append(f"Форма: {shape_names.get(shape, shape)}")
        if rembg and media_kind == "image":
            effects.append("Фон удален (AI)")
        if stroke and media_kind == "image":
            effects.append("Белая обводка")
        if start_time > 0 and media_kind == "video":
            effects.append(f"Старт: {start_time}с")
        effects_str = f" ({', '.join(effects)})" if effects else ""
        
        success_title = "😀 **Эмоут (100×100) успешно добавлен!**" if is_emoji_pack else "🎉 **Стикер успешно добавлен!**"
        count_label = "Эмоутов в наборе" if is_emoji_pack else "Стикеров в наборе"
        link_label = "Открыть эмоут-пак в Telegram" if is_emoji_pack else "Открыть стикерпак в Telegram"

        msg_text = (
            f"{pack_overflow_note}"
            f"{success_title}\n\n"
            f"📦 Пак: **{pack_title}**\n"
            f"🔢 {count_label}: **{count}**\n"
            f"🎭 Эмодзи: {chosen_emoji}{effects_str}\n\n"
            f"👉 [{link_label}]({pack_url})"
        )
        return True, msg_text, new_sticker_id, new_unique_id, pack_name
        
    finally:
        for p in [temp_img_out, final_output_path]:
            if os.path.exists(p):
                try: os.remove(p)
                except Exception: pass


async def handle_media_upload(
    message: Message,
    bot: Bot,
    file_id: str,
    file_size: int,
    file_ext: str,
    media_kind: str,
    state: FSMContext,
    user_id: Optional[int] = None,
    first_name: Optional[str] = None,
    caption: Optional[str] = None,
    status_message: Optional[Message] = None,
    forced_emoji: Optional[str] = None,
    stock_mode: bool = False
):
    if user_id is None:
        user_id = message.from_user.id
    if first_name is None:
        first_name = message.from_user.first_name or "User"
    effective_caption = caption if caption is not None else (message.caption or "")
    
    if file_size > MAX_FILE_SIZE_BYTES:
        await message.answer(
            f"⚠️ Файл слишком большой ({round(file_size / (1024*1024), 1)} МБ).\n"
            "Telegram Bot API поддерживает файлы размером только до 20 МБ."
        )
        return
        
    if status_message:
        status_msg = status_message
        await status_msg.edit_text("⏳ Загружаю файл...")
    else:
        status_msg = await message.answer("⏳ Загружаю файл...")
    
    unique_key = f"{user_id}_{uuid.uuid4().hex[:8]}"
    raw_input_path = str(TEMP_DIR / f"raw_{unique_key}{file_ext}")
    
    try:
        await bot.download(file=file_id, destination=raw_input_path)
        
        if media_kind == "image" and check_is_animated_media(raw_input_path):
            media_kind = "video"
        elif media_kind == "video" and not stock_mode and not check_is_animated_media(raw_input_path):
            # Static image in video container (e.g. WebM VP9 sticker) -> decode to RGBA PNG for styling
            dec_png = str(TEMP_DIR / f"dec_{unique_key}.png")
            try:
                cmd_dec = [
                    "ffmpeg", "-y", "-v", "error",
                    "-c:v", "libvpx-vp9",
                    "-i", raw_input_path,
                    "-vframes", "1",
                    "-pix_fmt", "rgba",
                    dec_png
                ]
                proc = await asyncio.create_subprocess_exec(
                    *cmd_dec,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE,
                    **SUBPROCESS_KWARGS
                )
                await proc.communicate()
                if os.path.exists(dec_png) and os.path.getsize(dec_png) > 0:
                    raw_input_path = dec_png
                    media_kind = "image"
            except Exception:
                pass
            
        user_settings = await db.get_or_create_user(user_id)
        if stock_mode:
            shape = "fit"
            stroke = False
            rembg = False
        else:
            shape = user_settings.get("default_shape", "fit")
            stroke = bool(user_settings.get("add_stroke", 0))
            rembg = bool(user_settings.get("auto_rembg", 0))
            
        caption_emoji = extract_emoji_from_text(effective_caption)
        if forced_emoji:
            emoji = forced_emoji
        elif caption_emoji:
            emoji = caption_emoji
        else:
            # Smart auto-detection of relevant emoji
            emoji = detect_relevant_emoji(
                image_path=raw_input_path,
                caption=effective_caption,
                filename=os.path.basename(raw_input_path),
                default_fallback=user_settings.get("default_emoji")
            )
        start_time = parse_timecode(effective_caption)
        
        ok, res_text, new_stk_id, new_uid, p_name = await process_and_add_to_pack(
            bot=bot,
            user_id=user_id,
            first_name=first_name,
            raw_input_path=raw_input_path,
            media_kind=media_kind,
            chosen_emoji=emoji,
            shape=shape,
            rembg=rembg,
            stroke=stroke,
            status_msg=status_msg,
            state=state,
            start_time=start_time
        )
        
        reply_markup = get_undo_keyboard(new_stk_id, new_uid or "", p_name or "") if (ok and new_stk_id) else None
            
        await status_msg.edit_text(
            res_text,
            reply_markup=reply_markup,
            parse_mode="Markdown",
            disable_web_page_preview=False
        )
    except Exception as e:
        await status_msg.edit_text(f"❌ Ошибка обработки: {e}")
    finally:
        if os.path.exists(raw_input_path):
            try: os.remove(raw_input_path)
            except Exception: pass


# --- ALBUM (MEDIA GROUP) PROCESSOR ---

async def process_media_group(media_group_id: str, bot: Bot, state: FSMContext):
    """Processes an entire album of photos/videos with unified progress."""
    await asyncio.sleep(0.9)
    
    messages = _media_groups.pop(media_group_id, [])
    _media_group_tasks.pop(media_group_id, None)
    
    if not messages:
        return
        
    first_msg = messages[0]
    user_id = first_msg.from_user.id
    first_name = first_msg.from_user.first_name or "User"
    total = len(messages)
    
    status_msg = await first_msg.answer(f"📦 **Обнаружен альбом из {total} медиа!**\n⏳ Начинаю обработку...")
    
    user_settings = await db.get_or_create_user(user_id)
    shape = user_settings.get("default_shape", "fit")
    stroke = bool(user_settings.get("add_stroke", 0))
    rembg = bool(user_settings.get("auto_rembg", 0))
    default_emoji = user_settings.get("default_emoji", "⭐")
    
    added_count = 0
    errors = []
    
    for idx, msg in enumerate(messages, start=1):
        await status_msg.edit_text(f"⏳ **Обработка альбома:** {idx} из {total}...")
        
        file_id = None
        file_ext = ".jpg"
        media_kind = "image"
        
        if msg.photo:
            file_id = msg.photo[-1].file_id
            file_ext = ".jpg"
            media_kind = "image"
        elif msg.video:
            file_id = msg.video.file_id
            file_ext = ".mp4"
            media_kind = "video"
        elif msg.document:
            file_id = msg.document.file_id
            fname = (msg.document.file_name or "").lower()
            file_ext = os.path.splitext(fname)[1] or ".png"
            media_kind = "video" if file_ext in SUPPORTED_VIDEO_EXTENSIONS else "image"
            
        if not file_id:
            continue
            
        unique_key = f"{user_id}_{uuid.uuid4().hex[:8]}"
        raw_path = str(TEMP_DIR / f"raw_{unique_key}{file_ext}")
        
        try:
            await bot.download(file=file_id, destination=raw_path)
            if media_kind == "image" and check_is_animated_media(raw_path):
                media_kind = "video"
                
            caption_emoji = extract_emoji_from_text(msg.caption)
            if caption_emoji:
                item_emoji = caption_emoji
            else:
                item_emoji = detect_relevant_emoji(
                    image_path=raw_path,
                    caption=msg.caption or "",
                    default_fallback=default_emoji
                )
            start_time = parse_timecode(msg.caption)
            
            ok, text, _, _, _ = await process_and_add_to_pack(
                bot=bot,
                user_id=user_id,
                first_name=first_name,
                raw_input_path=raw_path,
                media_kind=media_kind,
                chosen_emoji=item_emoji,
                shape=shape,
                rembg=rembg,
                stroke=stroke,
                status_msg=None,
                state=state,
                start_time=start_time
            )
            if ok:
                added_count += 1
            else:
                errors.append(f"#{idx}: {text}")
        except Exception as e:
            errors.append(f"#{idx}: {e}")
        finally:
            if os.path.exists(raw_path):
                try: os.remove(raw_path)
                except Exception: pass
                
    active_pack = await db.get_active_pack(user_id)
    pack_name = active_pack["name"] if active_pack else ""
    pack_title = active_pack["title"] if active_pack else "Стикерпак"
    pack_url = f"https://t.me/addstickers/{pack_name}"
    
    summary_text = (
        f"🎉 **Альбом успешно обработан!**\n\n"
        f"✅ Добавлено стикеров: **{added_count} из {total}**\n"
        f"📦 Пак: **{pack_title}**\n\n"
        f"👉 [Открыть стикерпак в Telegram]({pack_url})"
    )
    if errors:
        summary_text += f"\n\n⚠️ Замечания ({len(errors)}):\n" + "\n".join(errors[:3])
        
    await status_msg.edit_text(summary_text, parse_mode="Markdown", disable_web_page_preview=False)


# --- ROUTERS ---

@router.message(F.photo)
async def handle_photo(message: Message, bot: Bot, state: FSMContext):
    if message.media_group_id:
        if message.media_group_id not in _media_groups:
            _media_groups[message.media_group_id] = [message]
            _media_group_tasks[message.media_group_id] = asyncio.create_task(
                process_media_group(message.media_group_id, bot, state)
            )
        else:
            _media_groups[message.media_group_id].append(message)
        return

    photo = message.photo[-1]
    await handle_media_upload(
        message=message,
        bot=bot,
        file_id=photo.file_id,
        file_size=photo.file_size or 0,
        file_ext=".jpg",
        media_kind="image",
        state=state
    )


# --- ISOLATED EMOTE BUILDER MODE (/emotes) ---

async def activate_emote_builder(target_message: Message, user_id: int, first_name: str, state: FSMContext, edit: bool = False):
    await state.set_state(EmoteBuilderStates.active)
    emoji_packs = await db.get_user_packs(user_id, sticker_type="custom_emoji")
    if emoji_packs:
        active_pack = await db.get_active_pack(user_id)
        if not active_pack or active_pack.get("sticker_type") != "custom_emoji":
            await db.update_user_settings(user_id, active_pack_id=emoji_packs[0]["id"])
            active_pack = emoji_packs[0]
        await state.update_data(pending_pack_title=None, pending_pack_format=None, pending_pack_type=None)
        pack_desc = f"Активный эмоут-пак: **{active_pack['title']}** (`https://t.me/addstickers/{active_pack['name']}`)"
    else:
        await state.update_data(
            pending_pack_title=f"{first_name} Эмоуты #1",
            pending_pack_format="video",
            pending_pack_type="custom_emoji"
        )
        pack_desc = "У вас пока нет эмоут-пака — он **создастся автоматически** при отправке первого файла!"

    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="📋 Копировать чужой пак ➔ Эмоуты", callback_data="pack:clone_prompt")],
        [InlineKeyboardButton(text="❌ Выйти из режима эмоутов", callback_data="exit_emotes")]
    ])
    text = (
        "😀 **Изолированный режим: Билдер Эмоутов (100×100)**\n\n"
        f"{pack_desc}\n\n"
        "В этом режиме **всё**, что вы отправляете, сразу конвертируется в `100×100` и добавляется в эмоут-пак:\n"
        "• Картинки, GIF, короткие видео\n"
        "• Любые **стикеры** (свои или чужие — без лишних вопросов!)\n"
        "• **`.zip` архивы** с эмоутами (7TV / BTTV / Discord)\n\n"
        "👉 Отправляйте материалы или скопируйте целый чужой пак кнопкой ниже."
    )
    if edit:
        await target_message.edit_text(text, reply_markup=kb, parse_mode="Markdown")
    else:
        await target_message.answer(text, reply_markup=kb, parse_mode="Markdown")


@router.message(Command("emotes", "emoji"))
async def cmd_emotes(message: Message, state: FSMContext):
    await activate_emote_builder(
        message,
        user_id=message.from_user.id,
        first_name=message.from_user.first_name or "User",
        state=state,
        edit=False
    )


@router.callback_query(F.data == "menu:emotes")
async def cb_menu_emotes(call: CallbackQuery, state: FSMContext):
    await activate_emote_builder(
        call.message,
        user_id=call.from_user.id,
        first_name=call.from_user.first_name or "User",
        state=state,
        edit=True
    )
    await call.answer()


@router.callback_query(F.data == "exit_emotes")
async def cb_exit_emotes(call: CallbackQuery, state: FSMContext):
    await state.clear()
    await call.message.edit_text(
        "✅ Вы вышли из режима билдера эмоутов.\n"
        "Бот вернулся в обычный режим работы с активным паком (/packs)."
    )
    await call.answer()


# --- MEDIA CONVERTER COMMAND (MP4 <-> GIF) ---

@router.message(Command("converter", "gif", "convert"))
async def cmd_converter(message: Message, state: FSMContext):
    await state.set_state(ConverterStates.waiting_for_media)
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="❌ Выйти из конвертера", callback_data="exit_converter")]
    ])
    await message.answer(
        "🎬 **Режим медиа-конвертера (MP4 ⇄ GIF)**\n\n"
        "В этом режиме медиа **не добавляется в стикерпак**, а быстро конвертируется:\n"
        "• **Видео (MP4 / MOV)** ➡️ зацикленный Telegram GIF или файл `.gif`\n"
        "• **GIF-анимация** ➡️ Telegram MP4 или файл `.gif`\n\n"
        "📤 **Отправьте видео или GIF-анимацию прямо сейчас:**",
        reply_markup=kb,
        parse_mode="Markdown"
    )

@router.callback_query(F.data == "exit_converter")
async def cb_exit_converter(call: CallbackQuery, state: FSMContext):
    await state.clear()
    await call.message.edit_text(
        "✅ Вы вышли из режима конвертера.\n"
        "Теперь при отправке фото, GIF или видео они снова будут автоматически добавляться в ваш стикерпак!"
    )
    await call.answer()


@router.message(F.video)
async def handle_video(message: Message, bot: Bot, state: FSMContext):
    if message.media_group_id:
        if message.media_group_id not in _media_groups:
            _media_groups[message.media_group_id] = [message]
            _media_group_tasks[message.media_group_id] = asyncio.create_task(
                process_media_group(message.media_group_id, bot, state)
            )
        else:
            _media_groups[message.media_group_id].append(message)
        return

    video = message.video
    caption = message.caption or ""
    current_state = await state.get_state()
    is_converter_mode = (
        current_state == ConverterStates.waiting_for_media.state
        or any(cmd in caption.lower() for cmd in ["/converter", "/gif", "/convert"])
    )
    if is_converter_mode:
        kb = get_video_options_keyboard(video.file_id, ".mp4", is_animation=False, caption=caption)
        await message.answer(
            "📹 **Получено видео (MP4)!**\nВыберите действие для конвертера:",
            reply_markup=kb,
            parse_mode="Markdown"
        )
        return

    # Direct addition as sticker into active pack!
    await handle_media_upload(
        message=message,
        bot=bot,
        file_id=video.file_id,
        file_size=video.file_size or 0,
        file_ext=".mp4",
        media_kind="video",
        state=state
    )


@router.message(F.animation)
async def handle_animation(message: Message, bot: Bot, state: FSMContext):
    anim = message.animation
    caption = message.caption or ""
    current_state = await state.get_state()
    is_converter_mode = (
        current_state == ConverterStates.waiting_for_media.state
        or any(cmd in caption.lower() for cmd in ["/converter", "/gif", "/convert"])
    )
    if is_converter_mode:
        kb = get_video_options_keyboard(anim.file_id, ".mp4", is_animation=True, caption=caption)
        await message.answer(
            "🎞 **Получена GIF-анимация Telegram!**\nВыберите действие для конвертера:",
            reply_markup=kb,
            parse_mode="Markdown"
        )
        return

    # Direct automatic addition as sticker into active pack!
    await handle_media_upload(
        message=message,
        bot=bot,
        file_id=anim.file_id,
        file_size=anim.file_size or 0,
        file_ext=".mp4",
        media_kind="video",
        state=state
    )


@router.message(F.document)
async def handle_document(message: Message, bot: Bot, state: FSMContext):
    if message.media_group_id:
        if message.media_group_id not in _media_groups:
            _media_groups[message.media_group_id] = [message]
            _media_group_tasks[message.media_group_id] = asyncio.create_task(
                process_media_group(message.media_group_id, bot, state)
            )
        else:
            _media_groups[message.media_group_id].append(message)
        return

    doc = message.document
    mime = (doc.mime_type or "").lower()
    file_name = (doc.file_name or "").lower()
    ext = os.path.splitext(file_name)[1].lower()
    
    is_zip = (
        ext == ".zip"
        or mime in ("application/zip", "application/x-zip-compressed", "multipart/x-zip")
    )
    is_image = (
        mime.startswith("image/")
        or ext in SUPPORTED_IMAGE_EXTENSIONS
        or "avif" in mime
    )
    is_video = (
        mime.startswith("video/")
        or ext in SUPPORTED_VIDEO_EXTENSIONS
        or mime == "image/gif"
        or ext == ".gif"
    )

    if is_zip:
        await process_zip_batch(message, bot, doc, state)
        return
    
    if is_image and not (mime == "image/gif" or ext == ".gif"):
        chosen_ext = ext if ext in SUPPORTED_IMAGE_EXTENSIONS else ".png"
        await handle_media_upload(
            message=message,
            bot=bot,
            file_id=doc.file_id,
            file_size=doc.file_size or 0,
            file_ext=chosen_ext,
            media_kind="image",
            state=state
        )
    elif is_video:
        chosen_ext = ext if ext in SUPPORTED_VIDEO_EXTENSIONS else ".mp4"
        caption = message.caption or ""
        current_state = await state.get_state()
        is_converter_mode = (
            current_state == ConverterStates.waiting_for_media.state
            or any(cmd in caption.lower() for cmd in ["/converter", "/gif", "/convert"])
        )
        if is_converter_mode:
            kb = get_video_options_keyboard(doc.file_id, chosen_ext, is_animation=False, caption=caption)
            await message.answer(
                f"📹 **Получен файл ({doc.file_name})!**\nВыберите действие для конвертера:",
                reply_markup=kb,
                parse_mode="Markdown"
            )
            return

        # Direct automatic addition as sticker into active pack!
        await handle_media_upload(
            message=message,
            bot=bot,
            file_id=doc.file_id,
            file_size=doc.file_size or 0,
            file_ext=chosen_ext,
            media_kind="video",
            state=state
        )
    else:
        await message.answer(
            "⚠️ Формат файла не распознан как изображение, видео или ZIP-архив.\n"
            "Поддерживаются: AVIF, JPG, PNG, WEBP, HEIC, GIF, MP4, MOV, WEBM, ZIP."
        )


async def process_zip_batch(message: Message, bot: Bot, doc: Any, state: FSMContext):
    """Extracts media from a .zip archive and batch-adds them to the active pack."""
    import shutil
    user_id = message.from_user.id
    first_name = message.from_user.first_name or "User"

    if (doc.file_size or 0) > MAX_FILE_SIZE_BYTES:
        await message.answer(
            f"⚠️ ZIP-архив слишком большой ({round((doc.file_size or 0) / (1024 * 1024), 1)} МБ).\n"
            "Telegram Bot API позволяет загружать файлы до 20 МБ."
        )
        return

    status_msg = await message.answer("📦 **Скачиваю и распаковываю ZIP-архив...**", parse_mode="Markdown")
    uid = f"{user_id}_{uuid.uuid4().hex[:8]}"
    zip_path = str(TEMP_DIR / f"batch_{uid}.zip")
    extract_dir = str(TEMP_DIR / f"extract_{uid}")

    try:
        await bot.download(file=doc.file_id, destination=zip_path)
        items = extract_media_from_zip(zip_path, extract_dir, max_files=50)
        if not items:
            await status_msg.edit_text("⚠️ В архиве не найдено поддерживаемых изображений или GIF/видео.")
            return

        user_settings = await db.get_or_create_user(user_id)
        shape = user_settings.get("default_shape", "fit")
        stroke = bool(user_settings.get("add_stroke", 0))
        rembg = bool(user_settings.get("auto_rembg", 0))
        default_emoji = user_settings.get("default_emoji", "⭐")

        total = len(items)
        added_count = 0
        failed_count = 0
        last_pack_name = None
        last_error = ""

        for idx, (file_path, media_kind, orig_name) in enumerate(items, start=1):
            if idx == 1 or idx % 5 == 0 or idx == total:
                try:
                    await status_msg.edit_text(
                        f"📦 **Обработка архива:** {idx}/{total} (`{orig_name}`)",
                        parse_mode="Markdown"
                    )
                except Exception:
                    pass

            if media_kind == "image" and check_is_animated_media(file_path):
                media_kind = "video"

            item_emoji = detect_relevant_emoji(
                image_path=file_path,
                caption="",
                filename=orig_name,
                default_fallback=default_emoji
            )
            ok, res_text, _, _, p_name = await process_and_add_to_pack(
                bot=bot,
                user_id=user_id,
                first_name=first_name,
                raw_input_path=file_path,
                media_kind=media_kind,
                chosen_emoji=item_emoji,
                shape=shape,
                rembg=rembg,
                stroke=stroke,
                status_msg=None,
                state=state
            )
            if ok:
                added_count += 1
                last_pack_name = p_name
            else:
                failed_count += 1
                last_error = res_text

        pack_url = f"https://t.me/addstickers/{last_pack_name}" if last_pack_name else ""
        summary = (
            f"📦 **Пакетный импорт из ZIP завершён!**\n\n"
            f"✅ Добавлено в пак: **{added_count}** из **{total}**\n"
        )
        if failed_count > 0:
            summary += f"⚠️ Пропущено/ошибок: **{failed_count}** ({last_error})\n"
        if pack_url:
            summary += f"\n👉 [Открыть пак в Telegram]({pack_url})"

        await status_msg.edit_text(summary, parse_mode="Markdown", disable_web_page_preview=False)
    except Exception as e:
        await status_msg.edit_text(f"❌ Ошибка при распаковке ZIP: {e}")
    finally:
        if os.path.exists(zip_path):
            try:
                os.remove(zip_path)
            except Exception:
                pass
        if os.path.exists(extract_dir):
            shutil.rmtree(extract_dir, ignore_errors=True)


@router.message(F.sticker)
async def handle_sticker(message: Message, bot: Bot, state: FSMContext):
    sticker = message.sticker
    
    if sticker.is_animated:
        await message.answer(
            "⚠️ Это векторный TGS-стикер. Telegram Bot API поддерживает создание "
            "статичных (WebP) и видео (WebM) стикеров.\n"
            "Пожалуйста, отправьте обычный (WebP) или видеостикер (WebM), фото, видео или GIF."
        )
        return

    # 0. Check if user is initializing a new pack with this sticker!
    state_data = await state.get_data()
    pending_title = state_data.get("pending_pack_title")
    curr_state = await state.get_state()
    
    if pending_title or curr_state in (PackStates.waiting_for_first_media.state, EmoteBuilderStates.active.state):
        is_video = sticker.is_video
        ext = ".webm" if is_video else ".webp"
        kind = "video" if is_video else "image"
        await handle_media_upload(
            message=message,
            bot=bot,
            file_id=sticker.file_id,
            file_size=sticker.file_size or 0,
            file_ext=ext,
            media_kind=kind,
            state=state,
            forced_emoji=sticker.emoji or "⭐",
            stock_mode=True
        )
        return

    # 1. Check if sticker belongs to user's own pack
    set_name = sticker.set_name
    bot_info = await bot.get_me()
    is_user_own_pack = False
    pack = None
    
    if set_name:
        pack = await db.get_pack_by_name(set_name)
        if pack and pack["user_id"] == message.from_user.id:
            is_user_own_pack = True
        elif set_name.startswith(f"s{message.from_user.id}_") and set_name.endswith(f"_by_{bot_info.username}"):
            is_user_own_pack = True

    if is_user_own_pack:
        pack_title = pack["title"] if pack else set_name
        text = (
            f"🏷 **Стикер из вашего пака «{pack_title}»**\n"
            f"Привязанный эмодзи: {sticker.emoji or '—'}\n\n"
            "Что вы хотите сделать с этим стикером?"
        )
        await message.answer(
            text,
            reply_markup=get_own_sticker_keyboard(
                sticker.file_id,
                file_unique_id=sticker.file_unique_id or "",
                set_name=set_name or "",
                emoji=sticker.emoji or "⭐"
            ),
            parse_mode="Markdown"
        )
        return

    # 2. External sticker
    fmt_str = "📹 видеостикер" if sticker.is_video else "🖼 фотостикер"
    text = (
        f"📥 **Обнаружен чужой {fmt_str}!**\n"
        f"Привязанный эмодзи: {sticker.emoji or '⭐'}\n\n"
        "Выберите действие или скопируйте весь этот набор целиком:"
    )
    await message.answer(
        text,
        reply_markup=get_external_sticker_keyboard(
            sticker.file_id,
            emoji=sticker.emoji or "⭐",
            set_name=set_name or ""
        ),
        parse_mode="Markdown"
    )


# --- GENERAL ACTION CALLBACK DISPATCHER (16-byte safe keys) ---

async def clone_entire_sticker_set(
    bot: Bot,
    status_msg: Message,
    user_id: int,
    first_name: str,
    source_set_name: str,
    target_type: str = "custom_emoji"
) -> Optional[Dict[str, Any]]:
    """
    Clones an entire Telegram sticker/emoji set into a new editable pack
    (either 100x100 custom_emoji pack or 512x512 regular pack).
    """
    if not source_set_name:
        await status_msg.edit_text("❌ Не удалось определить исходный набор.")
        return None

    try:
        source_set = await bot.get_sticker_set(name=source_set_name)
    except Exception as e:
        await status_msg.edit_text(f"❌ Не удалось загрузить набор из Telegram: {e}")
        return None

    if not source_set or not source_set.stickers:
        await status_msg.edit_text("⚠️ В исходном наборе нет стикеров.")
        return None

    is_emoji = (target_type == "custom_emoji")
    target_size = 100 if is_emoji else 512
    suffix = " (Эмоуты)" if is_emoji else " (Копия)"
    new_title = f"{source_set.title[:64 - len(suffix)]}{suffix}"

    bot_info = await bot.get_me()
    bot_username = bot_info.username
    new_pack_name = generate_pack_name(bot_username, user_id, new_title)
    pack_format = "video"  # Unified format accepts both static & animated items

    stickers = source_set.stickers
    total = len(stickers)
    await status_msg.edit_text(
        f"📦 **Копирую набор «{source_set.title}» ({total} шт.)**\n"
        f"Целевой формат: {'😀 Эмоут-пак (100×100)' if is_emoji else '🎭 Стикерпак (512×512)'}\n"
        f"⏳ Начинаю обработку...",
        parse_mode="Markdown"
    )

    loop = asyncio.get_running_loop()
    pack_record: Optional[Dict[str, Any]] = None
    added = 0
    skipped_tgs = 0
    failed = 0
    last_err = ""
    max_limit = 200 if is_emoji else 120

    for idx, s in enumerate(stickers, start=1):
        if s.is_animated:
            skipped_tgs += 1
            continue

        if idx == 1 or idx % 5 == 0 or idx == total:
            try:
                await status_msg.edit_text(
                    f"📦 **Копирую «{source_set.title}»:** {idx}/{total} (добавлено: {added})",
                    parse_mode="Markdown"
                )
            except Exception:
                pass

        uid = f"{user_id}_{uuid.uuid4().hex[:8]}"
        raw_path = ""
        temp_png = str(TEMP_DIR / f"clone_png_{uid}.png")
        out_webm = str(TEMP_DIR / f"clone_out_{uid}.webm")

        try:
            tg_file = await bot.get_file(s.file_id)
            raw_ext = os.path.splitext(tg_file.file_path or "")[1].lower() or (".webm" if s.is_video else ".webp")
            raw_path = str(TEMP_DIR / f"clone_raw_{uid}{raw_ext}")
            await bot.download_file(tg_file.file_path, destination=raw_path)

            is_anim = s.is_video and check_is_animated_media(raw_path)
            if is_anim:
                await process_video(
                    input_path=raw_path,
                    output_path=out_webm,
                    shape="fit",
                    target_size=target_size,
                    exact_square=is_emoji
                )
            else:
                if raw_ext == ".webm":
                    cmd_dec = [
                        "ffmpeg", "-y", "-v", "error",
                        "-c:v", "libvpx-vp9",
                        "-i", raw_path,
                        "-vframes", "1",
                        "-pix_fmt", "rgba",
                        temp_png
                    ]
                    proc = await asyncio.create_subprocess_exec(
                        *cmd_dec,
                        stdout=asyncio.subprocess.PIPE,
                        stderr=asyncio.subprocess.PIPE,
                        **SUBPROCESS_KWARGS
                    )
                    await proc.communicate()
                    src_img = temp_png
                else:
                    src_img = raw_path

                proc_png = str(TEMP_DIR / f"clone_proc_{uid}.png")
                await loop.run_in_executor(
                    None,
                    process_image,
                    src_img,
                    proc_png,
                    "fit",
                    False,
                    False,
                    "PNG",
                    target_size,
                    is_emoji
                )
                await convert_image_to_webm_sticker(proc_png, out_webm)
                if os.path.exists(proc_png):
                    try:
                        os.remove(proc_png)
                    except Exception:
                        pass

            chosen_emoji = s.emoji or "⭐"
            if pack_record is None:
                ok, err = await create_new_sticker_pack(
                    bot=bot,
                    user_id=user_id,
                    pack_name=new_pack_name,
                    title=new_title,
                    sticker_format=pack_format,
                    file_path=out_webm,
                    emoji=chosen_emoji,
                    sticker_type=target_type
                )
                if not ok:
                    failed += 1
                    last_err = str(err)
                    continue
                pack_id = await db.create_pack(
                    user_id, new_pack_name, new_title, pack_format, sticker_type=target_type
                )
                pack_record = await db.get_pack(pack_id)
            else:
                count_now = await db.get_pack_stickers_count(pack_record["id"])
                if count_now >= max_limit:
                    ok_ov, _, ov_pack = await auto_create_overflow_pack(
                        bot=bot,
                        user_id=user_id,
                        bot_username=bot_username,
                        old_pack=pack_record,
                        file_path=out_webm,
                        chosen_emoji=chosen_emoji
                    )
                    if ok_ov and ov_pack:
                        pack_record = ov_pack
                    else:
                        failed += 1
                        continue
                else:
                    ok, err = await add_sticker_to_pack(
                        bot=bot,
                        user_id=user_id,
                        pack_name=pack_record["name"],
                        sticker_format=pack_format,
                        file_path=out_webm,
                        emoji=chosen_emoji
                    )
                    if not ok:
                        failed += 1
                        last_err = str(err)
                        continue

            await db.add_sticker_record(
                pack_id=pack_record["id"],
                user_id=user_id,
                file_id=f"clone_{uid}",
                file_unique_id=f"clone_{uid}",
                emoji=chosen_emoji
            )
            added += 1
        except Exception as item_err:
            failed += 1
            last_err = str(item_err)
        finally:
            for p in (raw_path, temp_png, out_webm):
                if p and os.path.exists(p):
                    try:
                        os.remove(p)
                    except Exception:
                        pass

    if not pack_record:
        await status_msg.edit_text(f"❌ Не удалось скопировать набор: {last_err or 'все элементы пропущены'}")
        return None

    pack_url = f"https://t.me/addstickers/{pack_record['name']}"
    report = (
        f"✅ **Пак полностью скопирован и готов к редактированию!**\n\n"
        f"📦 Новый пак: **{pack_record['title']}**\n"
        f"➕ Скопировано: **{added}** из **{total}**\n"
    )
    if skipped_tgs:
        report += f"⏭ Пропущено векторных (TGS): **{skipped_tgs}**\n"
    if failed:
        report += f"⚠️ Ошибок: **{failed}** ({last_err})\n"
    report += f"\n👉 [Открыть в Telegram]({pack_url})"

    await status_msg.edit_text(
        report,
        reply_markup=get_pack_details_keyboard(pack_record, is_active=True),
        parse_mode="Markdown",
        disable_web_page_preview=False
    )
    return pack_record



@router.callback_query(F.data.startswith("act:"))
async def cb_action_dispatcher(call: CallbackQuery, bot: Bot, state: FSMContext):
    key = call.data[4:]
    if key == "cancel":
        await call.message.delete()
        await call.answer("Отменено")
        return
        
    action_data = get_action(key)
    if not action_data:
        await call.answer("Кнопка устарела. Отправьте файл заново.", show_alert=True)
        return
        
    act = action_data.get("act")
    
    # 1. Delete sticker
    if act == "del":
        stk_id = action_data.get("stk_id")
        uid = action_data.get("uid")
        pack_name = action_data.get("pack")
        success, err = await delete_sticker_from_pack(
            bot, stk_id, pack_name=pack_name, file_unique_id=uid
        )
        if success:
            await db.delete_sticker_by_file_id(stk_id)
            await call.message.edit_text("🗑 Стикер успешно удален из набора.")
        else:
            await call.message.edit_text(f"❌ Ошибка удаления: {err}")
        await call.answer()
        return

    # 2. Edit Emoji
    if act == "editemoji":
        stk_id = action_data.get("stk_id")
        await state.set_state(StickerEditStates.waiting_for_new_emoji)
        await state.update_data(edit_sticker_file_id=stk_id)
        await call.message.edit_text(
            "✏️ Отправьте один новый эмодзи для этого стикера (например: 🔥, 😂, 😎):"
        )
        await call.answer()
        return

    # 3. Make Cover (position 0)
    if act == "makecover":
        stk_id = action_data.get("stk_id")
        success, err = await set_sticker_cover_position(bot, stk_id)
        if success:
            await call.message.edit_text("⭐️ Стикер перемещен на первое место и стал обложкой набора!")
        else:
            await call.message.edit_text(f"❌ Ошибка при смене обложки: {err}")
        await call.answer()
        return

    # 4a. Restyle menu (select shape)
    if act == "restyle_menu":
        stk_id = action_data.get("stk_id")
        uid = action_data.get("uid", "")
        pack_name = action_data.get("pack", "")
        kb = get_restyle_shape_keyboard(stk_id, uid, pack_name)
        await call.message.edit_text(
            "📐 **Выберите новую форму для стикера:**\n"
            "Стикер будет перевырезан в выбранную форму с сохранением белой обводки.",
            reply_markup=kb,
            parse_mode="Markdown"
        )
        await call.answer()
        return

    # 4b. Back to own sticker menu
    if act == "back_to_own":
        stk_id = action_data.get("stk_id")
        uid = action_data.get("uid", "")
        pack_name = action_data.get("pack", "")
        kb = get_own_sticker_keyboard(stk_id, file_unique_id=uid, set_name=pack_name)
        await call.message.edit_text(
            "🏷 **Стикер из вашего набора**\nЧто вы хотите сделать с этим стикером?",
            reply_markup=kb,
            parse_mode="Markdown"
        )
        await call.answer()
        return

    # 4c. Do restyle with selected shape
    if act == "do_restyle":
        shape = action_data.get("shape", "fit")
        stk_id = action_data.get("stk_id")
        uid = action_data.get("uid", "")
        pack_name = action_data.get("pack", "")
        
        shape_names = {
            "fit": "Стандарт / Исходная",
            "square": "Квадрат",
            "circle": "Круг",
            "rounded": "Скругление",
            "heart": "Сердечко"
        }
        shape_title = shape_names.get(shape, shape)
        
        await call.message.edit_text(f"⏳ Переделываю стикер в форму «{shape_title}»...")
        
        if not pack_name:
            active_pack = await db.get_active_pack(call.from_user.id)
            if active_pack:
                pack_name = active_pack["name"]
                
        if not pack_name:
            await call.message.edit_text("❌ Ошибка: не удалось определить стикерпак.")
            await call.answer()
            return

        set_details = await get_pack_details(bot, pack_name)
        old_sticker = None
        old_index = -1
        if set_details and set_details.stickers:
            for idx, s in enumerate(set_details.stickers):
                if (uid and s.file_unique_id == uid) or s.file_id == stk_id:
                    old_sticker = s
                    old_index = idx
                    break

        emoji = old_sticker.emoji if old_sticker else "⭐"
        canonical_old_id = old_sticker.file_id if old_sticker else stk_id
        is_video_set = any(s.is_video for s in set_details.stickers) if (set_details and set_details.stickers) else True
        restyle_is_emoji = (getattr(set_details, "sticker_type", "regular") == "custom_emoji")
        restyle_target_size = 100 if restyle_is_emoji else 512

        unique_id = f"{call.from_user.id}_{uuid.uuid4().hex[:8]}"
        raw_path = None
        dec_png = str(TEMP_DIR / f"dec_{unique_id}.png")
        proc_png = str(TEMP_DIR / f"proc_{unique_id}.png")
        out_webm = str(TEMP_DIR / f"out_{unique_id}.webm")

        try:
            file_info = await bot.get_file(canonical_old_id)
            raw_ext = os.path.splitext(file_info.file_path or "")[1].lower() or (".webm" if is_video_set else ".webp")
            raw_path = str(TEMP_DIR / f"raw_restyle_{unique_id}{raw_ext}")
            
            await bot.download_file(file_info.file_path, destination=raw_path)

            # Check if animated video
            is_anim_video = False
            if raw_ext == ".webm":
                try:
                    cmd_chk = [
                        "ffprobe", "-v", "error",
                        "-count_frames",
                        "-select_streams", "v:0",
                        "-show_entries", "stream=nb_read_frames",
                        "-of", "default=nokey=1:noprint_wrappers=1",
                        raw_path
                    ]
                    proc = await asyncio.create_subprocess_exec(
                        *cmd_chk,
                        stdout=asyncio.subprocess.PIPE,
                        stderr=asyncio.subprocess.PIPE,
                        **SUBPROCESS_KWARGS
                    )
                    stdout, _ = await proc.communicate()
                    cnt = int(stdout.decode().strip() or "1")
                    if cnt > 1:
                        is_anim_video = True
                except Exception:
                    is_anim_video = False

            if is_anim_video:
                final_file = await process_video(
                    input_path=raw_path,
                    output_path=out_webm,
                    shape=shape,
                    target_size=restyle_target_size,
                    exact_square=restyle_is_emoji
                )
                stk_format = "video"
            else:
                # Decode to RGBA PNG
                if raw_ext == ".webm":
                    cmd_dec = [
                        "ffmpeg", "-y", "-v", "error",
                        "-c:v", "libvpx-vp9",
                        "-i", raw_path,
                        "-vframes", "1",
                        "-pix_fmt", "rgba",
                        dec_png
                    ]
                    proc = await asyncio.create_subprocess_exec(
                    *cmd_dec,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE,
                    **SUBPROCESS_KWARGS
                )
                    await proc.communicate()
                else:
                    im = Image.open(raw_path).convert("RGBA")
                    im.save(dec_png, "PNG")

                user_settings = await db.get_or_create_user(call.from_user.id)
                stroke = bool(user_settings.get("add_stroke", 0))
                rembg = bool(user_settings.get("auto_rembg", 0))

                await asyncio.get_running_loop().run_in_executor(
                    None,
                    process_image,
                    dec_png,
                    proc_png,
                    shape,
                    rembg,
                    stroke,
                    "WEBP" if not is_video_set else "PNG",
                    restyle_target_size,
                    restyle_is_emoji
                )

                if is_video_set:
                    final_file = await convert_image_to_webm_sticker(proc_png, out_webm)
                    stk_format = "video"
                else:
                    final_file = proc_png
                    stk_format = "static"

            # 1. Add new sticker to pack FIRST (so pack never becomes empty)
            ok, err = await add_sticker_to_pack(
                bot=bot,
                user_id=call.from_user.id,
                pack_name=pack_name,
                sticker_format=stk_format,
                file_path=final_file,
                emoji=emoji
            )
            if not ok:
                await call.message.edit_text(f"❌ Не удалось обновить стикер: {err}")
                await call.answer()
                return

            # 2. If old was cover, set newly added sticker to cover position 0
            if old_index == 0:
                new_details = await bot.get_sticker_set(name=pack_name)
                if new_details and new_details.stickers:
                    await set_sticker_cover_position(bot, new_details.stickers[-1].file_id)

            # 3. Safely delete old sticker
            await delete_sticker_from_pack(
                bot=bot,
                sticker_file_id=canonical_old_id,
                pack_name=pack_name,
                file_unique_id=uid
            )
            await db.delete_sticker_by_file_id(canonical_old_id)

            # 4. Fetch updated pack details and send preview
            updated_details = await bot.get_sticker_set(name=pack_name)
            new_stk = None
            if updated_details and updated_details.stickers:
                new_stk = updated_details.stickers[0] if old_index == 0 else updated_details.stickers[-1]
                pack_rec = await db.get_pack_by_name(pack_name)
                if pack_rec:
                    await db.add_sticker_record(
                        pack_id=pack_rec["id"],
                        user_id=call.from_user.id,
                        file_id=new_stk.file_id,
                        file_unique_id=new_stk.file_unique_id,
                        emoji=emoji
                    )

            await call.message.edit_text(
                f"✅ **Форма успешно изменена на «{shape_title}»!**\n\n"
                f"📦 Пак: **{pack_name}**\n"
                f"🎭 Эмодзи: {emoji}"
            )
            if new_stk:
                await bot.send_sticker(
                    chat_id=call.message.chat.id,
                    sticker=new_stk.file_id,
                    reply_markup=get_own_sticker_keyboard(
                        new_stk.file_id,
                        file_unique_id=new_stk.file_unique_id,
                        set_name=pack_name
                    )
                )
        except Exception as e:
            await call.message.edit_text(f"❌ Ошибка изменения формы: {e}")
        finally:
            for p in [raw_path, dec_png, proc_png, out_webm]:
                if p and os.path.exists(p):
                    try: os.remove(p)
                    except Exception: pass
        await call.answer()
        return

    # 5. Clone external sticker (stock)
    if act == "clone_stock":
        stk_id = action_data.get("stk_id")
        emoji = action_data.get("emoji", "⭐")
        try:
            tg_file = await bot.get_file(stk_id)
            is_video = (tg_file.file_path or "").endswith(".webm")
            ext = ".webm" if is_video else ".webp"
            kind = "video" if is_video else "image"
            
            await handle_media_upload(
                message=call.message,
                bot=bot,
                file_id=stk_id,
                file_size=tg_file.file_size or 0,
                file_ext=ext,
                media_kind=kind,
                state=state,
                user_id=call.from_user.id,
                first_name=call.from_user.first_name or "User",
                forced_emoji=emoji,
                status_message=call.message,
                stock_mode=True
            )
        except Exception as e:
            await call.message.edit_text(f"❌ Ошибка добавления: {e}")
        await call.answer()
        return


    # 6. Clone external sticker (styled)
    if act == "clone_styled":
        stk_id = action_data.get("stk_id")
        emoji = action_data.get("emoji", "⭐")
        try:
            tg_file = await bot.get_file(stk_id)
            is_video = (tg_file.file_path or "").endswith(".webm")
            ext = ".webm" if is_video else ".webp"
            kind = "video" if is_video else "image"
            
            await handle_media_upload(
                message=call.message,
                bot=bot,
                file_id=stk_id,
                file_size=tg_file.file_size or 0,
                file_ext=ext,
                media_kind=kind,
                state=state,
                user_id=call.from_user.id,
                first_name=call.from_user.first_name or "User",
                forced_emoji=emoji,
                status_message=call.message,
                stock_mode=False
            )
        except Exception as e:
            await call.message.edit_text(f"❌ Ошибка добавления: {e}")
        await call.answer()
        return


    # 6b. Add any sticker (own or external) directly as 100x100 emote into emote pack
    if act == "to_emote_stk":
        stk_id = action_data.get("stk_id")
        emoji = action_data.get("emoji", "⭐")
        user_id = call.from_user.id
        first_name = call.from_user.first_name or "User"
        try:
            active_pack = await db.get_active_pack(user_id)
            if not active_pack or active_pack.get("sticker_type") != "custom_emoji":
                emote_packs = await db.get_user_packs(user_id, sticker_type="custom_emoji")
                if emote_packs:
                    await db.update_user_settings(user_id, active_pack_id=emote_packs[0]["id"])
                    await state.update_data(pending_pack_title=None, pending_pack_format=None, pending_pack_type=None)
                else:
                    await state.update_data(
                        pending_pack_title=f"{first_name} Эмоуты #1",
                        pending_pack_format="video",
                        pending_pack_type="custom_emoji"
                    )

            tg_file = await bot.get_file(stk_id)
            is_video = (tg_file.file_path or "").endswith(".webm")
            ext = ".webm" if is_video else ".webp"
            kind = "video" if is_video else "image"

            await handle_media_upload(
                message=call.message,
                bot=bot,
                file_id=stk_id,
                file_size=tg_file.file_size or 0,
                file_ext=ext,
                media_kind=kind,
                state=state,
                user_id=user_id,
                first_name=first_name,
                forced_emoji=emoji,
                status_message=call.message,
                stock_mode=True
            )
        except Exception as e:
            await call.message.edit_text(f"❌ Ошибка добавления эмоута: {e}")
        await call.answer()
        return

    # 6c. Clone entire sticker/emoji pack -> custom_emoji or regular pack
    if act in ("clone_pack_emoji", "clone_pack_regular"):
        source_set_name = action_data.get("pack", "")
        target_type = "custom_emoji" if act == "clone_pack_emoji" else "regular"
        await call.answer("Начинаю копирование пака...")
        await clone_entire_sticker_set(
            bot=bot,
            status_msg=call.message,
            user_id=call.from_user.id,
            first_name=call.from_user.first_name or "User",
            source_set_name=source_set_name,
            target_type=target_type
        )
        return

    # 7. Video to Sticker
    if act == "vid_to_stk":
        file_id = action_data.get("file_id")
        file_ext = action_data.get("ext", ".mp4")
        caption = action_data.get("caption", "")
        tg_file = await bot.get_file(file_id)
        await handle_media_upload(
            message=call.message,
            bot=bot,
            file_id=file_id,
            file_size=tg_file.file_size or 0,
            file_ext=file_ext,
            media_kind="video",
            state=state,
            user_id=call.from_user.id,
            first_name=call.from_user.first_name or "User",
            caption=caption,
            status_message=call.message
        )
        await call.answer()
        return

    # 8. Video to Telegram GIF
    if act == "vid_to_tggif":
        file_id = action_data.get("file_id")
        file_ext = action_data.get("ext", ".mp4")
        await call.message.edit_text("⏳ Конвертирую в зацикленный Telegram GIF...")
        
        uid = f"{call.from_user.id}_{uuid.uuid4().hex[:8]}"
        raw_p = str(TEMP_DIR / f"raw_{uid}{file_ext}")
        out_mp4 = str(TEMP_DIR / f"gif_{uid}.mp4")
        
        try:
            await bot.download(file=file_id, destination=raw_p)
            await convert_to_telegram_animation(raw_p, out_mp4)
            await bot.send_animation(
                chat_id=call.message.chat.id,
                animation=FSInputFile(out_mp4),
                caption="🎞 Зацикленный Telegram GIF"
            )
            await call.message.delete()
        except Exception as e:
            await call.message.edit_text(f"❌ Ошибка конвертации в GIF: {e}")
        finally:
            for p in [raw_p, out_mp4]:
                if os.path.exists(p):
                    try: os.remove(p)
                    except Exception: pass
        await call.answer()
        return

    # 9. Video to real .GIF file (downloadable document)
    if act == "vid_to_filegif":
        file_id = action_data.get("file_id")
        file_ext = action_data.get("ext", ".mp4")
        await call.message.edit_text("⏳ Создаю качественный .GIF файл для скачивания...")
        
        uid = f"{call.from_user.id}_{uuid.uuid4().hex[:8]}"
        raw_p = str(TEMP_DIR / f"raw_{uid}{file_ext}")
        out_gif = str(TEMP_DIR / f"animation_{uid}.gif")
        
        try:
            await bot.download(file=file_id, destination=raw_p)
            await convert_to_real_gif_file(raw_p, out_gif, fps=15, max_width=480)
            await bot.send_document(
                chat_id=call.message.chat.id,
                document=FSInputFile(out_gif, filename="animation.gif"),
                caption="💾 Настоящий .GIF файл (скачивается именно как gif, а не mp4)"
            )
            await call.message.delete()
        except Exception as e:
            await call.message.edit_text(f"❌ Ошибка создания .GIF файла: {e}")
        finally:
            for p in [raw_p, out_gif]:
                if os.path.exists(p):
                    try: os.remove(p)
                    except Exception: pass
        await call.answer()
        return


@router.message(StickerEditStates.waiting_for_new_emoji, F.text)
async def process_sticker_new_emoji(message: Message, state: FSMContext, bot: Bot):
    text = message.text.strip()
    if not text:
        await message.answer("Пожалуйста, отправьте эмодзи.")
        return
        
    emoji = text[:2]
    data = await state.get_data()
    sticker_file_id = data.get("edit_sticker_file_id")
    await state.clear()
    
    if not sticker_file_id:
        await message.answer("Ошибка: стикер не найден.")
        return
        
    success, err = await set_sticker_emojis(bot, sticker_file_id, [emoji])
    if success:
        await message.answer(f"✅ Эмодзи стикера успешно изменен на: {emoji}")
    else:
        await message.answer(f"❌ Ошибка Telegram при смене эмодзи: {err}")
