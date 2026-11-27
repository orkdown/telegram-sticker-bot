from typing import List, Dict, Any, Optional
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton
from services.action_cache import store_action

def get_pack_icon(pack: Optional[Dict[str, Any]]) -> str:
    if not pack:
        return "🖼"
    if pack.get("sticker_type") == "custom_emoji":
        return "😀"
    return "🌟" if pack.get("sticker_format") == "video" else "🖼"


def get_main_menu_keyboard(user_settings: Dict[str, Any], active_pack: Optional[Dict[str, Any]] = None) -> InlineKeyboardMarkup:
    shape = user_settings.get("default_shape", "fit")
    stroke = user_settings.get("add_stroke", 0)
    rembg = user_settings.get("auto_rembg", 0)
    emoji = user_settings.get("default_emoji", "⭐")
    
    shape_labels = {
        "fit": "📐 Квадрат / Авто",
        "square": "⏹ Квадрат",
        "circle": "⚪ Круг",
        "rounded": "🔲 Скругление",
        "heart": "❤️ Сердечко"
    }
    
    stroke_label = "✅ Белая обводка: ВКЛ" if stroke else "❌ Белая обводка: ВЫКЛ"
    rembg_label = "✅ Удаление фона (AI): ВКЛ" if rembg else "❌ Удаление фона (AI): ВЫКЛ"
    
    pack_title = active_pack["title"] if active_pack else "Не выбран"
    pack_icon = get_pack_icon(active_pack)
    
    buttons = [
        [
            InlineKeyboardButton(text=f"Пак: {pack_icon} {pack_title}", callback_data="menu:packs")
        ],
        [
            InlineKeyboardButton(text=f"Форма: {shape_labels.get(shape, 'Квадрат')}", callback_data="toggle:shape")
        ],
        [
            InlineKeyboardButton(text=stroke_label, callback_data="toggle:stroke")
        ],
        [
            InlineKeyboardButton(text=rembg_label, callback_data="toggle:rembg")
        ],
        [
            InlineKeyboardButton(text=f"Эмодзи по умолч.: {emoji}", callback_data="set:emoji"),
            InlineKeyboardButton(text="📁 Мои паки", callback_data="menu:packs")
        ],
        [
            InlineKeyboardButton(text="😀 Режим эмоут-билдера (100×100)", callback_data="menu:emotes")
        ],
        [
            InlineKeyboardButton(text="🎞 MP4 ⇄ GIF Конвертер", callback_data="tool:gif")
        ]
    ]
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def get_packs_keyboard(packs: List[Dict[str, Any]], active_pack_id: Optional[int]) -> InlineKeyboardMarkup:
    buttons = []
    
    for pack in packs:
        is_active = pack["id"] == active_pack_id
        prefix = "✅ " if is_active else "• "
        icon = get_pack_icon(pack)
        type_tag = " [100x100]" if pack.get("sticker_type") == "custom_emoji" else ""
        text = f"{prefix}{icon} {pack['title']}{type_tag}"
        buttons.append([InlineKeyboardButton(text=text, callback_data=f"pack:view:{pack['id']}")])
        
    buttons.append([
        InlineKeyboardButton(text="➕ Стикерпак (фото+видео)", callback_data="pack:new:video"),
        InlineKeyboardButton(text="➕ Фото-пак (WebP)", callback_data="pack:new:static")
    ])
    buttons.append([
        InlineKeyboardButton(text="😀 Создать эмоут-пак (100x100)", callback_data="pack:new_emoji:video")
    ])
    buttons.append([
        InlineKeyboardButton(text="📋 Копировать чужой пак ➔ Эмоуты", callback_data="pack:clone_prompt")
    ])
    buttons.append([
        InlineKeyboardButton(text="📥 Подключить существующий пак", callback_data="pack:import")
    ])
    buttons.append([
        InlineKeyboardButton(text="« Главное меню", callback_data="menu:main")
    ])
    
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def get_pack_details_keyboard(pack: Dict[str, Any], is_active: bool) -> InlineKeyboardMarkup:
    buttons = []
    is_emoji_pack = pack.get("sticker_type") == "custom_emoji"
    item_word = "эмоуты" if is_emoji_pack else "стикеры"
    items_cap = "Эмоуты" if is_emoji_pack else "Стикеры"
    
    # 1. Primary action: Add stickers/emotes to this pack
    buttons.append([
        InlineKeyboardButton(text=f"➕ Добавить {item_word} в этот пак", callback_data=f"pack:add_stickers:{pack['id']}")
    ])
    
    # 2. View/Edit individual items
    buttons.append([
        InlineKeyboardButton(text=f"📋 {items_cap} пака (просмотр и ред.)", callback_data=f"pack:browse:{pack['id']}:0")
    ])
    
    # 3. Activation button (if not already active)
    if not is_active:
        buttons.append([
            InlineKeyboardButton(text="⭐️ Сделать пак активным", callback_data=f"pack:activate:{pack['id']}")
        ])
        
    buttons.append([
        InlineKeyboardButton(text="🔗 Открыть в Telegram", url=f"https://t.me/addstickers/{pack['name']}"),
        InlineKeyboardButton(text="✏️ Переименовать", callback_data=f"pack:rename:{pack['id']}")
    ])
    buttons.append([
        InlineKeyboardButton(text="🗑 Удалить пак", callback_data=f"pack:delete:{pack['id']}"),
        InlineKeyboardButton(text="« Все паки", callback_data="menu:packs")
    ])
    
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def get_pack_stickers_browser_keyboard(
    pack_id: int,
    total_count: int,
    page: int,
    per_page: int,
    stickers_slice: List[Any]
) -> InlineKeyboardMarkup:
    buttons = []
    
    # Grid of stickers (e.g. 2 per row)
    row = []
    start_idx = page * per_page
    for i, stk in enumerate(stickers_slice):
        actual_idx = start_idx + i
        emoji = getattr(stk, "emoji", "⭐") or "⭐"
        is_cover = " ⭐️" if actual_idx == 0 else ""
        row.append(
            InlineKeyboardButton(
                text=f"{emoji} #{actual_idx + 1}{is_cover}",
                callback_data=f"pack:manage_stk:{pack_id}:{actual_idx}"
            )
        )
        if len(row) == 2:
            buttons.append(row)
            row = []
    if row:
        buttons.append(row)
        
    # Navigation row
    total_pages = max(1, (total_count + per_page - 1) // per_page)
    nav_row = []
    if page > 0:
        nav_row.append(InlineKeyboardButton(text="⬅️ Назад", callback_data=f"pack:browse:{pack_id}:{page - 1}"))
    nav_row.append(InlineKeyboardButton(text=f"Стр. {page + 1}/{total_pages}", callback_data="pack:noop"))
    if page < total_pages - 1:
        nav_row.append(InlineKeyboardButton(text="Вперед ➡️", callback_data=f"pack:browse:{pack_id}:{page + 1}"))
    buttons.append(nav_row)
    
    # Back to pack details
    buttons.append([
        InlineKeyboardButton(text="« Вернуться к паку", callback_data=f"pack:view:{pack_id}")
    ])
    
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def get_delete_confirm_keyboard(pack_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="⚠️ Да, удалить навсегда", callback_data=f"pack:confirm_delete:{pack_id}"),
            InlineKeyboardButton(text="❌ Отмена", callback_data=f"pack:view:{pack_id}")
        ]
    ])


def get_undo_keyboard(new_stk_id: str, file_unique_id: str = "", pack_name: str = "") -> InlineKeyboardMarkup:
    k = store_action({"act": "del", "stk_id": new_stk_id, "uid": file_unique_id, "pack": pack_name})
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="↩️ Отменить добавление (удалить)", callback_data=f"act:{k}")
        ]
    ])


def get_own_sticker_keyboard(
    sticker_file_id: str,
    file_unique_id: str = "",
    set_name: str = "",
    emoji: str = "⭐"
) -> InlineKeyboardMarkup:
    k_emoji = store_action({"act": "editemoji", "stk_id": sticker_file_id, "uid": file_unique_id, "pack": set_name})
    k_cover = store_action({"act": "makecover", "stk_id": sticker_file_id, "uid": file_unique_id, "pack": set_name})
    k_restyle_menu = store_action({"act": "restyle_menu", "stk_id": sticker_file_id, "uid": file_unique_id, "pack": set_name})
    k_to_emote = store_action({"act": "to_emote_stk", "stk_id": sticker_file_id, "emoji": emoji})
    k_del = store_action({"act": "del", "stk_id": sticker_file_id, "uid": file_unique_id, "pack": set_name})

    rows = [
        [
            InlineKeyboardButton(text="✏️ Изменить эмодзи", callback_data=f"act:{k_emoji}"),
            InlineKeyboardButton(text="⭐️ Сделать обложкой", callback_data=f"act:{k_cover}")
        ],
        [
            InlineKeyboardButton(text="🎨 Переделать форму", callback_data=f"act:{k_restyle_menu}"),
            InlineKeyboardButton(text="😀 В эмоут-пак (100×100)", callback_data=f"act:{k_to_emote}")
        ]
    ]
    if set_name:
        k_clone_pack = store_action({"act": "clone_pack_emoji", "pack": set_name})
        rows.append([
            InlineKeyboardButton(text="📦 Весь пак ➔ Эмоуты (100×100)", callback_data=f"act:{k_clone_pack}")
        ])
    rows.append([
        InlineKeyboardButton(text="🗑 Удалить из пака", callback_data=f"act:{k_del}"),
        InlineKeyboardButton(text="❌ Отмена", callback_data="act:cancel")
    ])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def get_restyle_shape_keyboard(stk_id: str, file_unique_id: str, pack_name: str) -> InlineKeyboardMarkup:
    k_fit = store_action({"act": "do_restyle", "stk_id": stk_id, "uid": file_unique_id, "pack": pack_name, "shape": "fit"})
    k_square = store_action({"act": "do_restyle", "stk_id": stk_id, "uid": file_unique_id, "pack": pack_name, "shape": "square"})
    k_circle = store_action({"act": "do_restyle", "stk_id": stk_id, "uid": file_unique_id, "pack": pack_name, "shape": "circle"})
    k_rounded = store_action({"act": "do_restyle", "stk_id": stk_id, "uid": file_unique_id, "pack": pack_name, "shape": "rounded"})
    k_heart = store_action({"act": "do_restyle", "stk_id": stk_id, "uid": file_unique_id, "pack": pack_name, "shape": "heart"})
    k_back = store_action({"act": "back_to_own", "stk_id": stk_id, "uid": file_unique_id, "pack": pack_name})
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="📐 Стандарт (fit)", callback_data=f"act:{k_fit}"),
            InlineKeyboardButton(text="⏹ Квадрат", callback_data=f"act:{k_square}")
        ],
        [
            InlineKeyboardButton(text="⚪ Круг", callback_data=f"act:{k_circle}"),
            InlineKeyboardButton(text="🔲 Скругление", callback_data=f"act:{k_rounded}")
        ],
        [
            InlineKeyboardButton(text="❤️ Сердечко", callback_data=f"act:{k_heart}")
        ],
        [
            InlineKeyboardButton(text="« Назад", callback_data=f"act:{k_back}")
        ]
    ])


def get_external_sticker_keyboard(
    sticker_file_id: str,
    emoji: str = "⭐",
    set_name: str = ""
) -> InlineKeyboardMarkup:
    k_stock = store_action({"act": "clone_stock", "stk_id": sticker_file_id, "emoji": emoji})
    k_styled = store_action({"act": "clone_styled", "stk_id": sticker_file_id, "emoji": emoji})
    k_emote = store_action({"act": "to_emote_stk", "stk_id": sticker_file_id, "emoji": emoji})
    rows = [
        [
            InlineKeyboardButton(text="📥 В активный пак (как есть)", callback_data=f"act:{k_stock}")
        ],
        [
            InlineKeyboardButton(text="🎨 В активный пак с обработкой", callback_data=f"act:{k_styled}")
        ],
        [
            InlineKeyboardButton(text="😀 Добавить как эмоут (100×100)", callback_data=f"act:{k_emote}")
        ]
    ]
    if set_name:
        k_pack_emoji = store_action({"act": "clone_pack_emoji", "pack": set_name})
        k_pack_reg = store_action({"act": "clone_pack_regular", "pack": set_name})
        rows.append([
            InlineKeyboardButton(text="📦 Весь пак ➔ Эмоуты (100×100)", callback_data=f"act:{k_pack_emoji}")
        ])
        rows.append([
            InlineKeyboardButton(text="📦 Весь пак ➔ Стикеры (512×512)", callback_data=f"act:{k_pack_reg}")
        ])
    rows.append([
        InlineKeyboardButton(text="❌ Отмена", callback_data="act:cancel")
    ])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def get_video_options_keyboard(file_id: str, file_ext: str, is_animation: bool, caption: str = "") -> InlineKeyboardMarkup:
    k_stk = store_action({"act": "vid_to_stk", "file_id": file_id, "ext": file_ext, "is_anim": is_animation, "caption": caption})
    k_tggif = store_action({"act": "vid_to_tggif", "file_id": file_id, "ext": file_ext})
    k_filegif = store_action({"act": "vid_to_filegif", "file_id": file_id, "ext": file_ext})
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="📥 Добавить как стикер в пак", callback_data=f"act:{k_stk}")
        ],
        [
            InlineKeyboardButton(text="🎞 В Telegram GIF", callback_data=f"act:{k_tggif}"),
            InlineKeyboardButton(text="💾 В файл .GIF (скачать)", callback_data=f"act:{k_filegif}")
        ]
    ])
