import os
import sys
import json
import asyncio
import logging
import threading
import urllib.request
import webbrowser
import tkinter as tk
from tkinter import ttk, messagebox, scrolledtext
from pathlib import Path

# Add current dir to sys.path
sys.path.insert(0, str(Path(__file__).resolve().parent))

from config import (
    BASE_DIR,
    TEMP_DIR,
    DATABASE_PATH,
    get_bot_token,
    save_bot_token,
    load_config
)
from database.db import init_db

# --- CUSTOM LOGGING HANDLER FOR TKINTER ---
class TkinterLogHandler(logging.Handler):
    def __init__(self, text_widget: scrolledtext.ScrolledText, root: tk.Tk):
        super().__init__()
        self.text_widget = text_widget
        self.root = root

    def emit(self, record):
        try:
            msg = self.format(record)
            level = record.levelname
            self.root.after(0, self._append_to_gui, msg, level)
        except Exception:
            pass

    def _append_to_gui(self, msg: str, level: str):
        try:
            self.text_widget.configure(state="normal")
            tag = "INFO"
            if level in ("ERROR", "CRITICAL"):
                tag = "ERROR"
            elif level == "WARNING":
                tag = "WARNING"
            elif "успешно" in msg.lower() or "готов к работе" in msg.lower():
                tag = "SUCCESS"

            self.text_widget.insert(tk.END, msg + "\n", tag)
            self.text_widget.see(tk.END)
            self.text_widget.configure(state="disabled")
        except Exception:
            pass


class StickerBotGUI:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title("Telegram Sticker Bot — Панель управления")
        self.root.geometry("780x680")
        self.root.minsize(700, 580)
        self.root.configure(bg="#181825")

        self.bot_thread: threading.Thread | None = None
        self.bot_loop: asyncio.AbstractEventLoop | None = None
        self.bot_task: asyncio.Task | None = None
        self.current_bot = None
        self.current_dp = None
        self.is_running = False
        self.bot_username = ""

        self._init_styles()
        self._build_ui()
        self._setup_logging()
        self._setup_cyrillic_clipboard_support()
        self._setup_context_menus()

        # Load saved token
        saved_token = get_bot_token()
        if saved_token:
            self.token_entry.insert(0, saved_token)

        self.root.protocol("WM_DELETE_WINDOW", self.on_close)

    def _setup_cyrillic_clipboard_support(self):
        """
        Global fix for Windows Tkinter bug: Ctrl+C, Ctrl+V, Ctrl+A, Ctrl+X, Ctrl+Z
        do not work in Entry and Text widgets when non-English (e.g. Russian Cyrillic)
        keyboard layout is active.
        """
        def _on_ctrl_key(event):
            # Check Ctrl modifier (state & 4 on Windows)
            if not (event.state & 4):
                return

            kc = event.keycode
            ks = (event.keysym or "").lower()
            w = event.widget

            # Ctrl + V (Paste) - 86, 'v', 'cyrillic_em', 'cyrillic_m'
            if kc == 86 or ks in ("v", "cyrillic_em", "cyrillic_m"):
                try:
                    clipboard_text = w.clipboard_get()
                    if hasattr(w, "selection_present") and w.selection_present():
                        w.delete(tk.SEL_FIRST, tk.SEL_LAST)
                    elif hasattr(w, "tag_ranges") and w.tag_ranges("sel"):
                        w.delete("sel.first", "sel.last")
                    w.insert(tk.INSERT, clipboard_text)
                    return "break"
                except Exception:
                    pass

            # Ctrl + C (Copy) - 67, 'c', 'cyrillic_es', 'cyrillic_s'
            elif kc == 67 or ks in ("c", "cyrillic_es", "cyrillic_s"):
                try:
                    if hasattr(w, "selection_present") and w.selection_present():
                        text = w.selection_get()
                    elif hasattr(w, "tag_ranges") and w.tag_ranges("sel"):
                        text = w.get("sel.first", "sel.last")
                    else:
                        text = ""
                    if text:
                        w.clipboard_clear()
                        w.clipboard_append(text)
                    return "break"
                except Exception:
                    pass

            # Ctrl + X (Cut) - 88, 'x', 'cyrillic_che', 'cyrillic_ch'
            elif kc == 88 or ks in ("x", "cyrillic_che", "cyrillic_ch"):
                try:
                    if hasattr(w, "selection_present") and w.selection_present():
                        text = w.selection_get()
                        w.clipboard_clear()
                        w.clipboard_append(text)
                        w.delete(tk.SEL_FIRST, tk.SEL_LAST)
                    elif hasattr(w, "tag_ranges") and w.tag_ranges("sel"):
                        text = w.get("sel.first", "sel.last")
                        w.clipboard_clear()
                        w.clipboard_append(text)
                        w.delete("sel.first", "sel.last")
                    return "break"
                except Exception:
                    pass

            # Ctrl + A (Select All) - 65, 'a', 'cyrillic_ef', 'cyrillic_f'
            elif kc == 65 or ks in ("a", "cyrillic_ef", "cyrillic_f"):
                if hasattr(w, "select_range"):
                    w.select_range(0, tk.END)
                    w.icursor(tk.END)
                    return "break"
                elif hasattr(w, "tag_add"):
                    w.tag_add("sel", "1.0", "end")
                    w.mark_set(tk.INSERT, "end")
                    return "break"

            # Ctrl + Z (Undo) - 90, 'z', 'cyrillic_ya'
            elif kc == 90 or ks in ("z", "cyrillic_ya"):
                try:
                    w.event_generate("<<Undo>>")
                    return "break"
                except Exception:
                    pass

        # Bind to Entry, Text, TEntry class-wide and root-wide
        for cls in ("Entry", "Text", "TEntry"):
            self.root.bind_class(cls, "<Control-KeyPress>", _on_ctrl_key, add="+")
        self.root.bind_all("<Control-KeyPress>", _on_ctrl_key, add="+")

    def _setup_context_menus(self):
        """Right-click context menu for entry and text widgets."""
        menu = tk.Menu(self.root, tearoff=0, bg="#252538", fg="#cdd6f4", activebackground="#45475a", activeforeground="#ffffff")
        
        def _copy(w):
            try:
                if hasattr(w, "selection_present") and w.selection_present():
                    t = w.selection_get()
                elif hasattr(w, "tag_ranges") and w.tag_ranges("sel"):
                    t = w.get("sel.first", "sel.last")
                else: t = ""
                if t:
                    w.clipboard_clear()
                    w.clipboard_append(t)
            except Exception: pass

        def _paste(w):
            try:
                t = w.clipboard_get()
                if hasattr(w, "selection_present") and w.selection_present():
                    w.delete(tk.SEL_FIRST, tk.SEL_LAST)
                elif hasattr(w, "tag_ranges") and w.tag_ranges("sel"):
                    w.delete("sel.first", "sel.last")
                w.insert(tk.INSERT, t)
            except Exception: pass

        def _cut(w):
            _copy(w)
            try:
                if hasattr(w, "selection_present") and w.selection_present():
                    w.delete(tk.SEL_FIRST, tk.SEL_LAST)
                elif hasattr(w, "tag_ranges") and w.tag_ranges("sel"):
                    w.delete("sel.first", "sel.last")
            except Exception: pass

        def _select_all(w):
            if hasattr(w, "select_range"):
                w.select_range(0, tk.END)
                w.icursor(tk.END)
            elif hasattr(w, "tag_add"):
                w.tag_add("sel", "1.0", "end")

        def _show_menu(event):
            w = event.widget
            menu.delete(0, tk.END)
            menu.add_command(label="📋 Вставить", command=lambda: _paste(w))
            menu.add_command(label="📄 Копировать", command=lambda: _copy(w))
            menu.add_command(label="✂️ Вырезать", command=lambda: _cut(w))
            menu.add_separator()
            menu.add_command(label="🔘 Выделить всё", command=lambda: _select_all(w))
            menu.tk_popup(event.x_root, event.y_root)

        self.token_entry.bind("<Button-3>", _show_menu)
        self.log_text.bind("<Button-3>", _show_menu)

    def _init_styles(self):
        style = ttk.Style()
        style.theme_use("clam")

        style.configure("TFrame", background="#181825")
        style.configure("Card.TFrame", background="#1e1e2e", relief="flat")
        
        style.configure(
            "Header.TLabel",
            background="#181825",
            foreground="#cdd6f4",
            font=("Segoe UI", 16, "bold")
        )
        style.configure(
            "SubHeader.TLabel",
            background="#181825",
            foreground="#a6adc8",
            font=("Segoe UI", 9)
        )
        style.configure(
            "CardLabel.TLabel",
            background="#1e1e2e",
            foreground="#cdd6f4",
            font=("Segoe UI", 10, "bold")
        )
        style.configure(
            "Muted.TLabel",
            background="#1e1e2e",
            foreground="#9399b2",
            font=("Segoe UI", 9)
        )
        style.configure(
            "StatusRunning.TLabel",
            background="#1e1e2e",
            foreground="#a6e3a1",
            font=("Segoe UI", 11, "bold")
        )
        style.configure(
            "StatusStopped.TLabel",
            background="#1e1e2e",
            foreground="#f38ba8",
            font=("Segoe UI", 11, "bold")
        )

        style.configure(
            "Primary.TButton",
            background="#89b4fa",
            foreground="#11111b",
            font=("Segoe UI", 10, "bold"),
            padding=6
        )
        style.map("Primary.TButton", background=[("active", "#b4befe")])

        style.configure(
            "Start.TButton",
            background="#a6e3a1",
            foreground="#11111b",
            font=("Segoe UI", 11, "bold"),
            padding=8
        )
        style.map("Start.TButton", background=[("active", "#94e2d5")])

        style.configure(
            "Stop.TButton",
            background="#f38ba8",
            foreground="#11111b",
            font=("Segoe UI", 11, "bold"),
            padding=8
        )
        style.map("Stop.TButton", background=[("active", "#eba0ac")])

    def _build_ui(self):
        main_container = ttk.Frame(self.root, padding=16)
        main_container.pack(fill=tk.BOTH, expand=True)

        # Header
        header_frame = ttk.Frame(main_container)
        header_frame.pack(fill=tk.X, pady=(0, 14))

        title_lbl = ttk.Label(header_frame, text="🤖 Telegram Sticker Bot", style="Header.TLabel")
        title_lbl.pack(anchor="w")
        sub_lbl = ttk.Label(
            header_frame,
            text="Создание и управление стикерами из любых фото, видео, GIF и стикеров (v2.0)",
            style="SubHeader.TLabel"
        )
        sub_lbl.pack(anchor="w")

        # --- CARD 1: BOT TOKEN SETTINGS ---
        token_card = ttk.Frame(main_container, style="Card.TFrame", padding=14)
        token_card.pack(fill=tk.X, pady=(0, 12))

        ttk.Label(token_card, text="🔑 Токен Telegram-бота (от @BotFather):", style="CardLabel.TLabel").pack(anchor="w")

        token_input_frame = ttk.Frame(token_card, style="Card.TFrame")
        token_input_frame.pack(fill=tk.X, pady=(6, 8))

        self.show_token_var = tk.BooleanVar(value=False)
        self.token_entry = tk.Entry(
            token_input_frame,
            show="*",
            font=("Consolas", 10),
            bg="#313244",
            fg="#cdd6f4",
            insertbackground="#cdd6f4",
            relief="flat",
            bd=4
        )
        self.token_entry.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 6))

        self.toggle_eye_btn = tk.Button(
            token_input_frame,
            text="👁",
            command=self._toggle_show_token,
            bg="#45475a",
            fg="#cdd6f4",
            relief="flat",
            font=("Segoe UI", 9)
        )
        self.toggle_eye_btn.pack(side=tk.LEFT, padx=(0, 6))

        paste_btn = tk.Button(
            token_input_frame,
            text="📋 Вставить",
            command=self._paste_token,
            bg="#45475a",
            fg="#cdd6f4",
            relief="flat",
            font=("Segoe UI", 9)
        )
        paste_btn.pack(side=tk.LEFT)

        # Actions on token
        token_btn_frame = ttk.Frame(token_card, style="Card.TFrame")
        token_btn_frame.pack(fill=tk.X)

        self.btn_check_token = tk.Button(
            token_btn_frame,
            text="🔍 Проверить токен",
            command=self._check_token,
            bg="#89b4fa",
            fg="#11111b",
            relief="flat",
            font=("Segoe UI", 9, "bold"),
            padx=10,
            pady=4
        )
        self.btn_check_token.pack(side=tk.LEFT, padx=(0, 8))

        self.btn_save_token = tk.Button(
            token_btn_frame,
            text="💾 Сохранить",
            command=self._save_token,
            bg="#45475a",
            fg="#cdd6f4",
            relief="flat",
            font=("Segoe UI", 9),
            padx=10,
            pady=4
        )
        self.btn_save_token.pack(side=tk.LEFT, padx=(0, 8))

        self.lbl_token_status = ttk.Label(token_btn_frame, text="", style="Muted.TLabel")
        self.lbl_token_status.pack(side=tk.LEFT, padx=6)

        # --- CARD 2: BOT CONTROL & ACTIONS ---
        control_card = ttk.Frame(main_container, style="Card.TFrame", padding=14)
        control_card.pack(fill=tk.X, pady=(0, 12))

        ctrl_header = ttk.Frame(control_card, style="Card.TFrame")
        ctrl_header.pack(fill=tk.X, pady=(0, 10))

        ttk.Label(ctrl_header, text="Статус бота:", style="CardLabel.TLabel").pack(side=tk.LEFT, padx=(0, 8))
        self.lbl_status = ttk.Label(ctrl_header, text="🔴 Остановлен", style="StatusStopped.TLabel")
        self.lbl_status.pack(side=tk.LEFT)

        # Start / Stop Button
        btn_action_frame = ttk.Frame(control_card, style="Card.TFrame")
        btn_action_frame.pack(fill=tk.X, pady=(0, 8))

        self.btn_toggle_bot = tk.Button(
            btn_action_frame,
            text="▶  ЗАПУСТИТЬ БОТА",
            command=self._toggle_bot,
            bg="#a6e3a1",
            fg="#11111b",
            font=("Segoe UI", 11, "bold"),
            relief="flat",
            pady=8,
            cursor="hand2"
        )
        self.btn_toggle_bot.pack(fill=tk.X)

        # Quick Links & Folder
        quick_frame = ttk.Frame(control_card, style="Card.TFrame")
        quick_frame.pack(fill=tk.X, pady=(6, 0))

        self.btn_open_tg = tk.Button(
            quick_frame,
            text="🌐 Открыть бота в Telegram",
            command=self._open_telegram,
            bg="#313244",
            fg="#89b4fa",
            relief="flat",
            font=("Segoe UI", 9, "bold"),
            padx=8,
            pady=4
        )
        self.btn_open_tg.pack(side=tk.LEFT, padx=(0, 8))

        self.btn_open_folder = tk.Button(
            quick_frame,
            text="📁 Папка данных (БД и кеш)",
            command=self._open_data_folder,
            bg="#313244",
            fg="#cdd6f4",
            relief="flat",
            font=("Segoe UI", 9),
            padx=8,
            pady=4
        )
        self.btn_open_folder.pack(side=tk.LEFT, padx=(0, 8))

        self.btn_clear_cache = tk.Button(
            quick_frame,
            text="🧹 Очистить временные файлы",
            command=self._clear_temp_cache,
            bg="#313244",
            fg="#cdd6f4",
            relief="flat",
            font=("Segoe UI", 9),
            padx=8,
            pady=4
        )
        self.btn_clear_cache.pack(side=tk.LEFT)

        # --- CARD 3: LIVE LOG VIEWER ---
        log_card = ttk.Frame(main_container, style="Card.TFrame", padding=14)
        log_card.pack(fill=tk.BOTH, expand=True)

        log_hdr = ttk.Frame(log_card, style="Card.TFrame")
        log_hdr.pack(fill=tk.X, pady=(0, 6))

        ttk.Label(log_hdr, text="📋 Журнал событий (лог в реальном времени):", style="CardLabel.TLabel").pack(side=tk.LEFT)

        btn_clear_log = tk.Button(
            log_hdr,
            text="Очистить",
            command=self._clear_logs,
            bg="#313244",
            fg="#9399b2",
            relief="flat",
            font=("Segoe UI", 8),
            padx=6,
            pady=2
        )
        btn_clear_log.pack(side=tk.RIGHT)

        self.log_text = scrolledtext.ScrolledText(
            log_card,
            bg="#11111b",
            fg="#cdd6f4",
            insertbackground="#cdd6f4",
            relief="flat",
            font=("Consolas", 9),
            wrap=tk.WORD,
            state="disabled",
            bd=0
        )
        self.log_text.pack(fill=tk.BOTH, expand=True)

        # Configure color tags
        self.log_text.tag_config("INFO", foreground="#cdd6f4")
        self.log_text.tag_config("WARNING", foreground="#f9e2af")
        self.log_text.tag_config("ERROR", foreground="#f38ba8")
        self.log_text.tag_config("SUCCESS", foreground="#a6e3a1")

    def _setup_logging(self):
        handler = TkinterLogHandler(self.log_text, self.root)
        handler.setFormatter(logging.Formatter("%(asctime)s - %(message)s", datefmt="%H:%M:%S"))
        
        root_logger = logging.getLogger()
        root_logger.setLevel(logging.INFO)
        root_logger.addHandler(handler)

    def _toggle_show_token(self):
        if self.show_token_var.get():
            self.token_entry.configure(show="*")
            self.show_token_var.set(False)
            self.toggle_eye_btn.configure(text="👁")
        else:
            self.token_entry.configure(show="")
            self.show_token_var.set(True)
            self.toggle_eye_btn.configure(text="🔒")

    def _paste_token(self):
        try:
            clipboard = self.root.clipboard_get().strip()
            if clipboard:
                self.token_entry.delete(0, tk.END)
                self.token_entry.insert(0, clipboard)
        except Exception:
            pass

    def _save_token(self):
        token = self.token_entry.get().strip()
        if not token:
            messagebox.showwarning("Внимание", "Введите токен бота перед сохранением!")
            return
        save_bot_token(token)
        self.lbl_token_status.configure(text="✅ Токен сохранен", foreground="#a6e3a1")

    def _check_token(self):
        token = self.token_entry.get().strip()
        if not token:
            messagebox.showwarning("Внимание", "Сначала введите токен бота!")
            return

        self.lbl_token_status.configure(text="⏳ Проверка...", foreground="#f9e2af")
        self.root.update_idletasks()

        def do_check():
            try:
                url = f"https://api.telegram.org/bot{token}/getMe"
                req = urllib.request.Request(url, headers={"User-Agent": "StickerBot/2.0"})
                with urllib.request.urlopen(req, timeout=8) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                    if data.get("ok"):
                        res = data["result"]
                        uname = res.get("username", "")
                        first_name = res.get("first_name", "")
                        self.bot_username = uname
                        self.root.after(
                            0,
                            lambda: self.lbl_token_status.configure(
                                text=f"✅ Подключен: @{uname} ({first_name})",
                                foreground="#a6e3a1"
                            )
                        )
                    else:
                        self.root.after(
                            0,
                            lambda: self.lbl_token_status.configure(
                                text="❌ Неверный ответ Telegram",
                                foreground="#f38ba8"
                            )
                        )
            except urllib.error.HTTPError as e:
                err_msg = f"❌ Ошибка {e.code}: Неверный токен"
                self.root.after(0, lambda: self.lbl_token_status.configure(text=err_msg, foreground="#f38ba8"))
            except Exception as e:
                err_msg = f"❌ Ошибка сети: {e}"
                self.root.after(0, lambda: self.lbl_token_status.configure(text=err_msg, foreground="#f38ba8"))

        threading.Thread(target=do_check, daemon=True).start()

    def _toggle_bot(self):
        if not self.is_running:
            self._start_bot()
        else:
            self._stop_bot()

    def _start_bot(self):
        token = self.token_entry.get().strip()
        if not token:
            messagebox.showwarning("Внимание", "Пожалуйста, введите токен Telegram-бота!")
            return

        save_bot_token(token)
        self.is_running = True
        self.btn_toggle_bot.configure(
            text="⏹  ОСТАНОВИТЬ БОТА",
            bg="#f38ba8",
            activebackground="#eba0ac"
        )
        self.lbl_status.configure(text="🟡 Запуск...", style="Muted.TLabel")

        self.bot_thread = threading.Thread(target=self._run_bot_thread, args=(token,), daemon=True)
        self.bot_thread.start()

    def _run_bot_thread(self, token: str):
        self.bot_loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self.bot_loop)
        
        try:
            self.bot_loop.run_until_complete(self._async_bot_main(token))
        except (asyncio.CancelledError, KeyboardInterrupt):
            pass
        except Exception as e:
            if "Event loop stopped" not in str(e):
                logging.error(f"Ошибка работы бота: {e}")
        finally:
            self.root.after(0, self._on_bot_stopped)

    async def _async_bot_main(self, token: str):
        from aiogram import Bot, Dispatcher
        from aiogram.enums import ParseMode
        from aiogram.client.default import DefaultBotProperties
        from aiogram.exceptions import TelegramConflictError
        from handlers import common, packs, media
        from main import set_commands

        await init_db()
        logging.info("База данных SQLite инициализирована.")

        # Pre-warm rembg model
        try:
            from services.image_processor import get_rembg_session
            asyncio.get_running_loop().run_in_executor(None, get_rembg_session)
        except Exception:
            pass

        bot = Bot(token=token, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
        dp = Dispatcher()
        self.current_bot = bot
        self.current_dp = dp

        dp.include_router(common.router)
        dp.include_router(packs.router)
        dp.include_router(media.router)

        bot_info = await bot.get_me()
        self.bot_username = bot_info.username
        logging.info(f"Бот @{bot_info.username} успешно авторизован в Telegram!")
        await set_commands(bot)

        # Update GUI status
        self.root.after(
            0,
            lambda: self.lbl_status.configure(
                text=f"🟢 Работает (@{bot_info.username})",
                style="StatusRunning.TLabel"
            )
        )

        try:
            await dp.start_polling(bot, allowed_updates=dp.resolve_used_update_types())
        except TelegramConflictError:
            logging.error(
                "❌ КОНФЛИКТ: Запущена другая копия бота с этим токеном!\n"
                "Telegram разрешает работу только одного экземпляра бота одновременно.\n"
                "Пожалуйста, закройте другие открытые окна или процессы с этим ботом."
            )
        except asyncio.CancelledError:
            pass
        finally:
            try:
                await bot.session.close()
            except Exception:
                pass

    def _stop_bot(self):
        if not self.is_running:
            return

        self.lbl_status.configure(text="🟡 Остановка...", style="Muted.TLabel")
        if self.current_dp and self.bot_loop and self.bot_loop.is_running():
            asyncio.run_coroutine_threadsafe(self.current_dp.stop_polling(), self.bot_loop)
        elif self.bot_loop and self.bot_loop.is_running():
            self.bot_loop.call_soon_threadsafe(self.bot_loop.stop)

    def _on_bot_stopped(self):
        self.is_running = False
        self.btn_toggle_bot.configure(
            text="▶  ЗАПУСТИТЬ БОТА",
            bg="#a6e3a1",
            activebackground="#94e2d5"
        )
        self.lbl_status.configure(text="🔴 Остановлен", style="StatusStopped.TLabel")
        logging.info("Бот полностью остановлен.")

    def _open_telegram(self):
        uname = self.bot_username
        if not uname:
            # Check from entry
            token = self.token_entry.get().strip()
            if ":" in token:
                # Try fallback
                pass
        if uname:
            webbrowser.open(f"https://t.me/{uname}")
        else:
            messagebox.showinfo("Информация", "Сначала запустите или проверьте бота, чтобы узнать его @username.")

    def _open_data_folder(self):
        try:
            os.startfile(str(BASE_DIR))
        except Exception as e:
            messagebox.showerror("Ошибка", f"Не удалось открыть папку: {e}")

    def _clear_temp_cache(self):
        count = 0
        if TEMP_DIR.exists():
            for p in TEMP_DIR.iterdir():
                if p.is_file():
                    try:
                        p.unlink()
                        count += 1
                    except Exception:
                        pass
        messagebox.showinfo("Успешно", f"Временные файлы очищены ({count} файлов удалено).")

    def _clear_logs(self):
        self.log_text.configure(state="normal")
        self.log_text.delete("1.0", tk.END)
        self.log_text.configure(state="disabled")

    def on_close(self):
        if self.is_running:
            if messagebox.askyesno("Выход", "Бот сейчас работает. Остановить бота и выйти?"):
                self._stop_bot()
                self.root.destroy()
        else:
            self.root.destroy()


def main():
    # If run with --cli, run headless main.py
    if "--cli" in sys.argv:
        from main import main as cli_main
        asyncio.run(cli_main())
        return

    root = tk.Tk()
    app = StickerBotGUI(root)
    root.mainloop()


if __name__ == "__main__":
    main()
