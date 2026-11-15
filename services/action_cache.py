import secrets
from typing import Dict, Any, Optional

# In-memory storage for callback action payloads (prevents Telegram's 64-byte BUTTON_DATA_INVALID error)
_cache: Dict[str, Dict[str, Any]] = {}

def store_action(data: Dict[str, Any]) -> str:
    """Stores action payload and returns short 12-char key for callback_data."""
    key = secrets.token_hex(6)
    _cache[key] = data
    if len(_cache) > 2000:
        # purge oldest
        oldest = next(iter(_cache))
        del _cache[oldest]
    return key

def get_action(key: str) -> Optional[Dict[str, Any]]:
    return _cache.get(key)
