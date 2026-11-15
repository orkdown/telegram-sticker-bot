import os
import sys
import json
import subprocess
from pathlib import Path
from dotenv import load_dotenv

# Subprocess creation flags (hides flashing console windows on Windows, empty on Linux/POSIX)
SUBPROCESS_KWARGS = {"creationflags": subprocess.CREATE_NO_WINDOW} if sys.platform == "win32" else {}

if getattr(sys, 'frozen', False):
    # PyInstaller execution
    BASE_DIR = Path(sys.executable).resolve().parent
    BUNDLE_DIR = Path(getattr(sys, '_MEIPASS', str(BASE_DIR)))
else:
    BASE_DIR = Path(__file__).resolve().parent
    BUNDLE_DIR = BASE_DIR

# Add local bin to PATH if it exists (for portable ffmpeg / ffprobe)
for candidate in [BASE_DIR / "bin", BUNDLE_DIR / "bin"]:
    if candidate.exists():
        os.environ["PATH"] = str(candidate) + os.pathsep + os.environ.get("PATH", "")

# Configure offline rembg model directory if bundled
for candidate in [BASE_DIR / "models", BUNDLE_DIR / "models"]:
    if candidate.exists():
        os.environ["U2NET_HOME"] = str(candidate)

# Load .env if present
env_file = BASE_DIR / ".env"
if env_file.exists():
    load_dotenv(env_file)

CONFIG_FILE = BASE_DIR / "config.json"

def load_config() -> dict:
    if CONFIG_FILE.exists():
        try:
            with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return {}
    return {}

def save_config(data: dict):
    try:
        with open(CONFIG_FILE, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
    except Exception as e:
        print(f"Error saving config: {e}")

def get_bot_token() -> str:
    cfg = load_config()
    token = cfg.get("bot_token", "").strip()
    if token:
        return token
    return os.getenv("BOT_TOKEN", "").strip()

def save_bot_token(token: str):
    token = token.strip()
    cfg = load_config()
    cfg["bot_token"] = token
    save_config(cfg)
    os.environ["BOT_TOKEN"] = token

BOT_TOKEN = get_bot_token()
DATABASE_PATH = BASE_DIR / "database" / "stickers.db"
TEMP_DIR = BASE_DIR / "temp"

# Ensure directories exist
DATABASE_PATH.parent.mkdir(parents=True, exist_ok=True)
TEMP_DIR.mkdir(parents=True, exist_ok=True)

# Telegram Bot API standard download limit: 20 MB
MAX_FILE_SIZE_BYTES = 20 * 1024 * 1024
