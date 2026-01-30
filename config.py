from __future__ import annotations

import os

from dataclasses import dataclass
from dotenv import load_dotenv

BOT_TOKEN = "PASTE_BOT_TOKEN_HERE"


@dataclass(frozen=True)
class Settings:
    bot_token: str
    db_path: str = "savings.db"
    reminder_days: int = 7
    default_language: str = "ru"


def load_settings() -> Settings:
    load_dotenv()
    token = os.getenv("BOT_TOKEN", "").strip() or BOT_TOKEN.strip()
    if not token or token == BOT_TOKEN:
        raise RuntimeError("Set BOT_TOKEN env var or update BOT_TOKEN in config.py")
    return Settings(bot_token=token)

