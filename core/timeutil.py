"""
core/timeutil.py
Единое «сейчас» редакции в часовом поясе газеты (Asia/Novosibirsk).

Все решения о свежести/ранжировании должны опираться на локальное время
округа, а не на UTC naive — иначе окно 24ч съезжает на ~7 часов.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional
from zoneinfo import ZoneInfo


def get_tz(name: str = "Asia/Novosibirsk") -> ZoneInfo:
    try:
        return ZoneInfo(name)
    except Exception:  # noqa: BLE001
        return ZoneInfo("UTC")


def now_local(tz_name: str = "Asia/Novosibirsk") -> datetime:
    """Текущее локальное время без tzinfo (naive local) — совместимо с остальным пайплайном."""
    return datetime.now(get_tz(tz_name)).replace(tzinfo=None)


def parse_run_date(date_str: str, tz_name: str = "Asia/Novosibirsk") -> datetime:
    """YYYY-MM-DD → полдень локального дня редакции (а не UTC-полночь)."""
    day = datetime.strptime(date_str, "%Y-%m-%d")
    return day.replace(hour=12, minute=0, second=0)


def ensure_naive_local(dt: Optional[datetime], tz_name: str = "Asia/Novosibirsk") -> Optional[datetime]:
    if dt is None:
        return None
    if dt.tzinfo is not None:
        return dt.astimezone(get_tz(tz_name)).replace(tzinfo=None)
    return dt
