import asyncio
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

from PIL import Image

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

import config  # noqa: E402
from database import db as db_module  # noqa: E402
from services.emoji_detector import detect_relevant_emoji  # noqa: E402
from services.image_processor import process_image  # noqa: E402
from services.sticker_service import create_new_sticker_pack  # noqa: E402
from services.video_processor import convert_image_to_webm_sticker, process_video  # noqa: E402
from services.zip_importer import extract_media_from_zip  # noqa: E402
from handlers import media as media_handlers  # noqa: E402


class TestEmoteBuilder(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = Path(tempfile.mkdtemp(prefix="tgstick_test_"))
        self.orig_db_path = db_module.DATABASE_PATH
        self.test_db_path = self.tmp_dir / "test_stickers.db"
        db_module.DATABASE_PATH = self.test_db_path

    def tearDown(self):
        db_module.DATABASE_PATH = self.orig_db_path
        shutil.rmtree(self.tmp_dir, ignore_errors=True)

    def test_db_migration_and_custom_emoji_packs(self):
        # Create legacy table without sticker_type
        conn = sqlite3.connect(self.test_db_path)
        conn.execute("""
            CREATE TABLE packs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                name TEXT UNIQUE NOT NULL,
                title TEXT NOT NULL,
                sticker_format TEXT NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        conn.execute(
            "INSERT INTO packs (user_id, name, title, sticker_format) VALUES (1, 'old_pack', 'Old Pack', 'video')"
        )
        conn.commit()
        conn.close()

        async def run():
            await db_module.init_db()
            old = await db_module.get_pack_by_name("old_pack")
            self.assertEqual(old["sticker_type"], "regular")

            emoji_pack_id = await db_module.create_pack(
                user_id=1,
                name="emoji_pack_by_bot",
                title="Twitch Emotes",
                sticker_format="video",
                sticker_type="custom_emoji",
            )
            active = await db_module.get_active_pack(1)
            self.assertEqual(active["id"], emoji_pack_id)
            self.assertEqual(active["sticker_type"], "custom_emoji")

            emoji_only = await db_module.get_user_packs(1, sticker_type="custom_emoji")
            self.assertEqual(len(emoji_only), 1)
            self.assertEqual(emoji_only[0]["name"], "emoji_pack_by_bot")

            regular_only = await db_module.get_user_packs(1, sticker_type="regular")
            self.assertEqual(len(regular_only), 1)
            self.assertEqual(regular_only[0]["name"], "old_pack")

        asyncio.run(run())

    def test_image_processor_100x100_all_shapes_and_stroke(self):
        src = self.tmp_dir / "wide.png"
        Image.new("RGBA", (320, 160), (255, 80, 40, 255)).save(src, "PNG")

        # Regular sticker should preserve 512x256 aspect ratio on "fit"
        out_reg = self.tmp_dir / "reg.webp"
        process_image(str(src), str(out_reg), shape="fit", target_size=512)
        with Image.open(out_reg) as im:
            self.assertEqual(im.size, (512, 256))

        # Custom emoji MUST always be strictly 100x100 for all shapes & stroke
        for shape in ("fit", "square", "circle", "rounded", "heart"):
            for stroke in (False, True):
                out_emo = self.tmp_dir / f"emo_{shape}_{stroke}.webp"
                process_image(
                    str(src),
                    str(out_emo),
                    shape=shape,
                    add_stroke=stroke,
                    output_format="WEBP",
                    target_size=100,
                    exact_square=True,
                )
                with Image.open(out_emo) as im:
                    self.assertEqual(
                        im.size,
                        (100, 100),
                        f"Expected 100x100 for shape={shape}, stroke={stroke}, got {im.size}",
                    )
                self.assertLessEqual(out_emo.stat().st_size, 256 * 1024)

    def test_video_processor_100x100_webm_vp9(self):
        # Create a 2-frame animated GIF (200x100)
        gif_path = self.tmp_dir / "anim.gif"
        f1 = Image.new("RGBA", (200, 100), (255, 0, 0, 255))
        f2 = Image.new("RGBA", (200, 100), (0, 0, 255, 255))
        f1.save(gif_path, save_all=True, append_images=[f2], duration=150, loop=0)

        async def run():
            for shape in ("fit", "square", "circle", "rounded"):
                out_webm = self.tmp_dir / f"emote_{shape}.webm"
                await process_video(
                    input_path=str(gif_path),
                    output_path=str(out_webm),
                    shape=shape,
                    target_size=100,
                    exact_square=True,
                )
                self.assertTrue(out_webm.exists())
                self.assertLessEqual(out_webm.stat().st_size, 256 * 1024)

                # Verify with ffprobe
                probe = subprocess.check_output(
                    [
                        "ffprobe",
                        "-v",
                        "error",
                        "-show_entries",
                        "stream=codec_name,codec_type,width,height",
                        "-of",
                        "json",
                        str(out_webm),
                    ],
                    **config.SUBPROCESS_KWARGS,
                )
                info = json.loads(probe.decode())
                streams = info.get("streams", [])
                self.assertEqual(len(streams), 1, "Expected 1 video stream and no audio")
                v = streams[0]
                self.assertEqual(v["codec_name"], "vp9")
                self.assertEqual(v["width"], 100)
                self.assertEqual(v["height"], 100)

            # Also verify static PNG -> 100x100 WebM
            png_100 = self.tmp_dir / "static_100.png"
            Image.new("RGBA", (100, 100), (0, 255, 0, 255)).save(png_100, "PNG")
            out_static_webm = self.tmp_dir / "static_100.webm"
            await convert_image_to_webm_sticker(str(png_100), str(out_static_webm))
            self.assertTrue(out_static_webm.exists())
            self.assertGreater(out_static_webm.stat().st_size, 0)

        asyncio.run(run())

    def test_zip_importer_security_and_filtering(self):
        zip_path = self.tmp_dir / "emotes.zip"
        img_bytes_path = self.tmp_dir / "sample.png"
        Image.new("RGBA", (64, 64), (10, 200, 10, 255)).save(img_bytes_path, "PNG")
        sample_bytes = img_bytes_path.read_bytes()

        with zipfile.ZipFile(zip_path, "w") as zf:
            zf.writestr("pepe.png", sample_bytes)
            zf.writestr("nested/cat.png", sample_bytes)
            zf.writestr("__MACOSX/._pepe.png", sample_bytes)
            zf.writestr("../../evil.png", sample_bytes)
            zf.writestr("readme.txt", b"ignore me")

        extract_dir = self.tmp_dir / "extracted"
        items = extract_media_from_zip(str(zip_path), str(extract_dir))
        names = [orig for _, _, orig in items]
        self.assertEqual(sorted(names), ["cat.png", "pepe.png"])
        for path, kind, _ in items:
            self.assertEqual(kind, "image")
            self.assertTrue(Path(path).exists())
            self.assertTrue(str(Path(path).resolve()).startswith(str(extract_dir.resolve())))

    def test_emoji_detector(self):
        self.assertEqual(detect_relevant_emoji(filename="pepe.png"), "🐸")
        self.assertIn(detect_relevant_emoji(filename="pepe_sad.png"), ("🐸", "😢"))
        self.assertEqual(detect_relevant_emoji(caption="это просто огонь"), "🔥")
        self.assertEqual(detect_relevant_emoji(filename="cat_vibing.gif"), "🐱")

    def test_sticker_service_and_handler_custom_emoji_flow(self):
        src = self.tmp_dir / "emote_src.png"
        Image.new("RGBA", (240, 120), (120, 40, 200, 255)).save(src, "PNG")

        async def run():
            await db_module.init_db()
            mock_bot = MagicMock()
            mock_bot.get_me = AsyncMock(return_value=SimpleNamespace(username="teststickerbot"))
            mock_bot.create_new_sticker_set = AsyncMock(return_value=True)
            mock_bot.add_sticker_to_set = AsyncMock(return_value=True)
            mock_bot.get_sticker_set = AsyncMock(
                return_value=SimpleNamespace(
                    sticker_type="custom_emoji",
                    stickers=[SimpleNamespace(file_id="fid_1", file_unique_id="uid_1", emoji="🔥")],
                )
            )

            # 1. Direct sticker_service test
            ok, err = await create_new_sticker_pack(
                bot=mock_bot,
                user_id=42,
                pack_name="s42_emotes_by_teststickerbot",
                title="My Emotes",
                sticker_format="video",
                file_path=str(src),
                emoji="🔥",
                sticker_type="custom_emoji",
            )
            self.assertTrue(ok, err)
            call_kwargs = mock_bot.create_new_sticker_set.call_args.kwargs
            self.assertEqual(call_kwargs["sticker_type"], "custom_emoji")

            # 2. Full process_and_add_to_pack with pending custom_emoji pack
            mock_state = MagicMock()
            mock_state.get_data = AsyncMock(
                return_value={
                    "pending_pack_title": "Twitch Pack",
                    "pending_pack_format": "video",
                    "pending_pack_type": "custom_emoji",
                }
            )
            mock_state.clear = AsyncMock()
            mock_state.get_state = AsyncMock(return_value=None)
            mock_state.update_data = AsyncMock()

            ok, res_text, stk_id, uid, pack_name = await media_handlers.process_and_add_to_pack(
                bot=mock_bot,
                user_id=42,
                first_name="Tester",
                raw_input_path=str(src),
                media_kind="image",
                chosen_emoji="🔥",
                shape="fit",
                rembg=False,
                stroke=False,
                status_msg=None,
                state=mock_state,
            )
            self.assertTrue(ok, res_text)
            self.assertIn("Эмоут (100×100)", res_text)
            self.assertEqual(stk_id, "fid_1")

            created_pack = await db_module.get_pack_by_name(pack_name)
            self.assertIsNotNone(created_pack)
            self.assertEqual(created_pack["sticker_type"], "custom_emoji")

            # 3. Overflow pack preserves custom_emoji
            ok_ov, _, new_pack = await media_handlers.auto_create_overflow_pack(
                bot=mock_bot,
                user_id=42,
                bot_username="teststickerbot",
                old_pack=created_pack,
                file_path=str(src),
                chosen_emoji="🔥",
            )
            self.assertTrue(ok_ov)
            self.assertEqual(new_pack["sticker_type"], "custom_emoji")
            self.assertEqual(new_pack["title"], "Twitch Pack #2")

        asyncio.run(run())

    def test_clone_entire_sticker_set_and_keyboards(self):
        from keyboards.inline import get_own_sticker_keyboard, get_external_sticker_keyboard

        # Verify keyboards include emote & pack-cloning actions
        kb_own = get_own_sticker_keyboard("stk_1", "uid_1", "my_pack_by_bot", emoji="🔥")
        own_texts = [btn.text for row in kb_own.inline_keyboard for btn in row]
        self.assertTrue(any("В эмоут-пак" in t for t in own_texts))
        self.assertTrue(any("Весь пак" in t for t in own_texts))

        kb_ext = get_external_sticker_keyboard("stk_2", emoji="😎", set_name="other_pack")
        ext_texts = [btn.text for row in kb_ext.inline_keyboard for btn in row]
        self.assertTrue(any("Добавить как эмоут" in t for t in ext_texts))
        self.assertTrue(any("Эмоуты (100×100)" in t for t in ext_texts))

        # Prepare real WebP and GIF->WebM source files for download_file mock
        src_webp = self.tmp_dir / "src.webp"
        Image.new("RGBA", (512, 256), (200, 100, 50, 255)).save(src_webp, "WEBP")

        async def run():
            await db_module.init_db()
            mock_bot = MagicMock()
            mock_bot.get_me = AsyncMock(return_value=SimpleNamespace(username="teststickerbot"))
            mock_bot.get_sticker_set = AsyncMock(
                return_value=SimpleNamespace(
                    title="Meme Pack",
                    sticker_type="regular",
                    stickers=[
                        SimpleNamespace(file_id="f1", file_unique_id="u1", emoji="😂", is_video=False, is_animated=False),
                        SimpleNamespace(file_id="f2", file_unique_id="u2", emoji="🔥", is_video=False, is_animated=True),
                    ],
                )
            )
            mock_bot.get_file = AsyncMock(return_value=SimpleNamespace(file_path="stickers/f1.webp", file_size=1234))

            async def fake_download(file_path, destination):
                shutil.copyfile(src_webp, destination)

            mock_bot.download_file = AsyncMock(side_effect=fake_download)
            mock_bot.create_new_sticker_set = AsyncMock(return_value=True)

            status_msg = MagicMock()
            status_msg.edit_text = AsyncMock()

            pack = await media_handlers.clone_entire_sticker_set(
                bot=mock_bot,
                status_msg=status_msg,
                user_id=77,
                first_name="Cloner",
                source_set_name="meme_pack",
                target_type="custom_emoji",
            )
            self.assertIsNotNone(pack)
            self.assertEqual(pack["sticker_type"], "custom_emoji")
            self.assertEqual(pack["title"], "Meme Pack (Эмоуты)")
            call_kwargs = mock_bot.create_new_sticker_set.call_args.kwargs
            self.assertEqual(call_kwargs["sticker_type"], "custom_emoji")

            # Last edit_text should report 1 copied, 1 TGS skipped
            last_text = status_msg.edit_text.call_args.args[0]
            self.assertIn("Скопировано: **1** из **2**", last_text)
            self.assertIn("Пропущено векторных (TGS): **1**", last_text)

        asyncio.run(run())


if __name__ == "__main__":
    unittest.main()
