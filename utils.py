from __future__ import annotations


def format_amount(amount: int, currency: str) -> str:
    formatted = f"{amount:,}".replace(",", " ")
    return f"{formatted} {currency}"


def progress_percent(current: int, target: int) -> int:
    if target <= 0:
        return 0
    return min(100, max(0, int(current * 100 / target)))


def progress_text(current: int, target: int) -> str:
    percent = progress_percent(current, target)
    return f"{percent}%"


def progress_bar(percent: int, width: int = 12) -> str:
    filled = int(width * percent / 100)
    empty = max(0, width - filled)
    return f"[{'█' * filled}{'░' * empty}]"


def username_or_id(username: str | None, telegram_id: int) -> str:
    return f"@{username}" if username else f"id:{telegram_id}"

