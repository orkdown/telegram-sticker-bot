from typing import Optional, List, Dict, Any
import aiosqlite
from config import DATABASE_PATH

async def init_db():
    async with aiosqlite.connect(DATABASE_PATH) as db:
        await db.execute("""
            CREATE TABLE IF NOT EXISTS users (
                user_id INTEGER PRIMARY KEY,
                active_pack_id INTEGER,
                default_shape TEXT DEFAULT 'fit',
                add_stroke INTEGER DEFAULT 0,
                auto_rembg INTEGER DEFAULT 0,
                default_emoji TEXT DEFAULT '⭐'
            )
        """)
        await db.execute("""
            CREATE TABLE IF NOT EXISTS packs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                name TEXT UNIQUE NOT NULL,
                title TEXT NOT NULL,
                sticker_format TEXT NOT NULL,
                sticker_type TEXT DEFAULT 'regular',
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        # Safe migration for existing databases without sticker_type column
        async with db.execute("PRAGMA table_info(packs)") as cursor:
            cols = [row[1] for row in await cursor.fetchall()]
        if "sticker_type" not in cols:
            await db.execute("ALTER TABLE packs ADD COLUMN sticker_type TEXT DEFAULT 'regular'")
        await db.execute("""
            CREATE TABLE IF NOT EXISTS stickers (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                pack_id INTEGER NOT NULL,
                user_id INTEGER NOT NULL,
                file_id TEXT NOT NULL,
                file_unique_id TEXT,
                emoji TEXT DEFAULT '⭐',
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (pack_id) REFERENCES packs(id) ON DELETE CASCADE
            )
        """)
        await db.commit()

async def get_or_create_user(user_id: int) -> Dict[str, Any]:
    async with aiosqlite.connect(DATABASE_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute("SELECT * FROM users WHERE user_id = ?", (user_id,)) as cursor:
            row = await cursor.fetchone()
            if row:
                return dict(row)
        
        await db.execute("INSERT OR IGNORE INTO users (user_id) VALUES (?)", (user_id,))
        await db.commit()
        async with db.execute("SELECT * FROM users WHERE user_id = ?", (user_id,)) as cursor:
            row = await cursor.fetchone()
            return dict(row)

async def update_user_settings(user_id: int, **kwargs):
    valid_fields = {'active_pack_id', 'default_shape', 'add_stroke', 'auto_rembg', 'default_emoji'}
    updates = {k: v for k, v in kwargs.items() if k in valid_fields}
    if not updates:
        return
    
    set_clause = ", ".join(f"{k} = ?" for k in updates.keys())
    values = list(updates.values()) + [user_id]
    
    async with aiosqlite.connect(DATABASE_PATH) as db:
        await db.execute(f"UPDATE users SET {set_clause} WHERE user_id = ?", values)
        await db.commit()

async def get_user_packs(
    user_id: int,
    sticker_format: Optional[str] = None,
    sticker_type: Optional[str] = None
) -> List[Dict[str, Any]]:
    async with aiosqlite.connect(DATABASE_PATH) as db:
        db.row_factory = aiosqlite.Row
        clauses = ["user_id = ?"]
        params: List[Any] = [user_id]
        if sticker_format:
            clauses.append("sticker_format = ?")
            params.append(sticker_format)
        if sticker_type:
            clauses.append("COALESCE(sticker_type, 'regular') = ?")
            params.append(sticker_type)
        query = f"SELECT * FROM packs WHERE {' AND '.join(clauses)} ORDER BY id DESC"
        
        async with db.execute(query, tuple(params)) as cursor:
            rows = await cursor.fetchall()
            return [dict(r) for r in rows]

async def get_pack(pack_id: int) -> Optional[Dict[str, Any]]:
    async with aiosqlite.connect(DATABASE_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute("SELECT * FROM packs WHERE id = ?", (pack_id,)) as cursor:
            row = await cursor.fetchone()
            return dict(row) if row else None

async def get_pack_by_name(name: str) -> Optional[Dict[str, Any]]:
    async with aiosqlite.connect(DATABASE_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute("SELECT * FROM packs WHERE name = ?", (name,)) as cursor:
            row = await cursor.fetchone()
            return dict(row) if row else None

async def get_active_pack(user_id: int, sticker_format: Optional[str] = None) -> Optional[Dict[str, Any]]:
    user = await get_or_create_user(user_id)
    active_pack_id = user.get("active_pack_id")
    
    if active_pack_id:
        pack = await get_pack(active_pack_id)
        if pack:
            # Video pack is Unified and accepts everything!
            if sticker_format is None or pack["sticker_format"] == sticker_format or pack["sticker_format"] == "video":
                return pack
    
    # Try finding pack of requested format
    packs = await db_get_packs_by_format(user_id, sticker_format)
    if packs:
        await update_user_settings(user_id, active_pack_id=packs[0]["id"])
        return packs[0]
        
    # Otherwise return any existing pack
    all_packs = await get_user_packs(user_id)
    if all_packs:
        await update_user_settings(user_id, active_pack_id=all_packs[0]["id"])
        return all_packs[0]
    
    return None

async def db_get_packs_by_format(user_id: int, sticker_format: Optional[str]):
    if not sticker_format:
        return []
    return await get_user_packs(user_id, sticker_format=sticker_format)

async def create_pack(
    user_id: int,
    name: str,
    title: str,
    sticker_format: str,
    sticker_type: str = "regular"
) -> int:
    async with aiosqlite.connect(DATABASE_PATH) as db:
        cursor = await db.execute(
            "INSERT INTO packs (user_id, name, title, sticker_format, sticker_type) VALUES (?, ?, ?, ?, ?)",
            (user_id, name, title, sticker_format, sticker_type)
        )
        pack_id = cursor.lastrowid
        await db.commit()
    
    # Set as active pack
    await update_user_settings(user_id, active_pack_id=pack_id)
    return pack_id

async def update_pack_title(pack_id: int, new_title: str):
    async with aiosqlite.connect(DATABASE_PATH) as db:
        await db.execute("UPDATE packs SET title = ? WHERE id = ?", (new_title, pack_id))
        await db.commit()

async def delete_pack(pack_id: int):
    async with aiosqlite.connect(DATABASE_PATH) as db:
        await db.execute("DELETE FROM stickers WHERE pack_id = ?", (pack_id,))
        await db.execute("DELETE FROM packs WHERE id = ?", (pack_id,))
        await db.commit()

async def add_sticker_record(pack_id: int, user_id: int, file_id: str, file_unique_id: str, emoji: str):
    async with aiosqlite.connect(DATABASE_PATH) as db:
        await db.execute(
            "INSERT INTO stickers (pack_id, user_id, file_id, file_unique_id, emoji) VALUES (?, ?, ?, ?, ?)",
            (pack_id, user_id, file_id, file_unique_id, emoji)
        )
        await db.commit()

async def get_pack_stickers_count(pack_id: int) -> int:
    async with aiosqlite.connect(DATABASE_PATH) as db:
        async with db.execute("SELECT COUNT(*) FROM stickers WHERE pack_id = ?", (pack_id,)) as cursor:
            row = await cursor.fetchone()
            return row[0] if row else 0

async def find_sticker_by_unique_id(file_unique_id: str) -> Optional[Dict[str, Any]]:
    async with aiosqlite.connect(DATABASE_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            "SELECT s.*, p.name as pack_name, p.title as pack_title FROM stickers s JOIN packs p ON s.pack_id = p.id WHERE s.file_unique_id = ?",
            (file_unique_id,)
        ) as cursor:
            row = await cursor.fetchone()
            return dict(row) if row else None

async def delete_sticker_by_unique_id(file_unique_id: str):
    async with aiosqlite.connect(DATABASE_PATH) as db:
        await db.execute("DELETE FROM stickers WHERE file_unique_id = ?", (file_unique_id,))
        await db.commit()

async def delete_sticker_by_file_id(file_id: str):
    async with aiosqlite.connect(DATABASE_PATH) as db:
        await db.execute("DELETE FROM stickers WHERE file_id = ? OR file_unique_id = ?", (file_id, file_id))
        await db.commit()

async def get_pack_stickers(pack_id: int) -> List[Dict[str, Any]]:
    async with aiosqlite.connect(DATABASE_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute("SELECT * FROM stickers WHERE pack_id = ? ORDER BY id ASC", (pack_id,)) as cursor:
            rows = await cursor.fetchall()
            return [dict(r) for r in rows]
