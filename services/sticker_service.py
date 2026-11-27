import re
import secrets
import string
from typing import Optional, Tuple, List
from aiogram import Bot
from aiogram.types import InputSticker, FSInputFile, StickerSet
from aiogram.exceptions import TelegramBadRequest

def sanitize_short_name(text: str) -> str:
    """Produces clean latin/digits string for pack short name."""
    s = re.sub(r'[^a-zA-Z0-9]', '', text)
    if not s or not s[0].isalpha():
        s = "p" + s
    return s[:16].lower()

def generate_pack_name(bot_username: str, user_id: int, title: str) -> str:
    """
    Generates a valid Telegram sticker set short name:
    - 1-64 characters
    - Only a-z, 0-9, and _
    - Starts with letter, no consecutive underscores
    - Ends with _by_<bot_username>
    """
    slug = sanitize_short_name(title)
    rand_suffix = ''.join(secrets.choice(string.ascii_lowercase + string.digits) for _ in range(6))
    bot_suffix = f"_by_{bot_username}"
    
    max_prefix = 64 - len(bot_suffix)
    prefix = f"s{user_id}_{slug}_{rand_suffix}"[:max_prefix]
    prefix = prefix.rstrip("_")
    
    return f"{prefix}{bot_suffix}"


async def create_new_sticker_pack(
    bot: Bot,
    user_id: int,
    pack_name: str,
    title: str,
    sticker_format: str, # "static" or "video"
    file_path: str,
    emoji: str = "⭐",
    sticker_type: str = "regular" # "regular" or "custom_emoji"
) -> Tuple[bool, Optional[str]]:
    """Creates a new sticker set (or custom emoji set) with the first sticker."""
    try:
        input_sticker = InputSticker(
            sticker=FSInputFile(file_path),
            format=sticker_format,
            emoji_list=[emoji]
        )
        await bot.create_new_sticker_set(
            user_id=user_id,
            name=pack_name,
            title=title,
            stickers=[input_sticker],
            sticker_format=sticker_format,
            sticker_type=sticker_type
        )
        return True, None
    except TelegramBadRequest as e:
        return False, str(e)
    except Exception as e:
        return False, f"Unexpected error: {e}"


async def add_sticker_to_pack(
    bot: Bot,
    user_id: int,
    pack_name: str,
    sticker_format: str,
    file_path: str,
    emoji: str = "⭐"
) -> Tuple[bool, Optional[str]]:
    """Adds a sticker to an existing sticker set."""
    try:
        input_sticker = InputSticker(
            sticker=FSInputFile(file_path),
            format=sticker_format,
            emoji_list=[emoji]
        )
        await bot.add_sticker_to_set(
            user_id=user_id,
            name=pack_name,
            sticker=input_sticker
        )
        return True, None
    except TelegramBadRequest as e:
        return False, str(e)
    except Exception as e:
        return False, f"Unexpected error: {e}"


async def delete_sticker_from_pack(
    bot: Bot,
    sticker_file_id: str,
    pack_name: Optional[str] = None,
    file_unique_id: Optional[str] = None
) -> Tuple[bool, Optional[str]]:
    """
    Deletes a sticker from a set.
    Safely resolves canonical file_id via get_sticker_set, checks set size,
    and gracefully handles STICKERSET_NOT_MODIFIED.
    """
    try:
        canonical_id = sticker_file_id
        if pack_name:
            try:
                set_details = await bot.get_sticker_set(name=pack_name)
                if set_details and set_details.stickers:
                    # Check if pack has only 1 sticker (Telegram requires sets to have >= 1 sticker)
                    if len(set_details.stickers) <= 1:
                        return False, (
                            "⚠️ Это единственный стикер в наборе!\n"
                            "По правилам Telegram, стикерпак не может оставаться пустым.\n"
                            "Чтобы удалить весь пак целиком, перейдите в /packs ➔ Удалить пак."
                        )
                    # Match by file_unique_id or file_id to get fresh canonical file_id
                    for s in set_details.stickers:
                        if (file_unique_id and s.file_unique_id == file_unique_id) or s.file_id == sticker_file_id:
                            canonical_id = s.file_id
                            break
            except Exception:
                pass

        await bot.delete_sticker_from_set(sticker=canonical_id)
        return True, None
    except TelegramBadRequest as e:
        err_msg = str(e)
        if "STICKERSET_NOT_MODIFIED" in err_msg:
            # If Telegram reports not modified, verify if sticker is already gone
            if pack_name:
                try:
                    s_set = await bot.get_sticker_set(name=pack_name)
                    if s_set and not any(s.file_unique_id == file_unique_id for s in s_set.stickers):
                        return True, None
                except Exception:
                    pass
            # If it was already removed / no longer present, treat as successful deletion
            return True, None
        return False, err_msg
    except Exception as e:
        return False, f"Unexpected error: {e}"


async def set_sticker_emojis(bot: Bot, sticker_file_id: str, emoji_list: List[str]) -> Tuple[bool, Optional[str]]:
    """Updates emoji list associated with a sticker."""
    try:
        await bot.set_sticker_emoji_list(sticker=sticker_file_id, emoji_list=emoji_list)
        return True, None
    except TelegramBadRequest as e:
        return False, str(e)
    except Exception as e:
        return False, f"Unexpected error: {e}"


async def set_sticker_cover_position(bot: Bot, sticker_file_id: str) -> Tuple[bool, Optional[str]]:
    """Moves sticker to position 0 (making it the cover of the pack)."""
    try:
        await bot.set_sticker_position_in_set(sticker=sticker_file_id, position=0)
        return True, None
    except TelegramBadRequest as e:
        return False, str(e)
    except Exception as e:
        return False, f"Unexpected error: {e}"


async def set_pack_title(bot: Bot, pack_name: str, new_title: str) -> Tuple[bool, Optional[str]]:
    """Changes sticker set title."""
    try:
        await bot.set_sticker_set_title(name=pack_name, title=new_title)
        return True, None
    except TelegramBadRequest as e:
        return False, str(e)
    except Exception as e:
        return False, f"Unexpected error: {e}"


async def delete_sticker_pack(bot: Bot, pack_name: str) -> Tuple[bool, Optional[str]]:
    """Completely deletes sticker set from Telegram."""
    try:
        await bot.delete_sticker_set(name=pack_name)
        return True, None
    except TelegramBadRequest as e:
        return False, str(e)
    except Exception as e:
        return False, f"Unexpected error: {e}"


async def get_pack_details(bot: Bot, pack_name: str) -> Optional[StickerSet]:
    """Fetches sticker set info from Telegram."""
    try:
        return await bot.get_sticker_set(name=pack_name)
    except Exception:
        return None
