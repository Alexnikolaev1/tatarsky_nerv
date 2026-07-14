"""
publisher/telegram_digest.py
Утренний дайджест редактору в Telegram (Bot API).

Нужны TELEGRAM_BOT_TOKEN и TELEGRAM_CHAT_ID (или через config.digest).
Без них — пропускаем без ошибки.
"""
from __future__ import annotations

import logging
import os
from typing import List, Optional

logger = logging.getLogger("tatarsky_nerv")


def build_digest_text(
    items: List,
    newspaper_name: str,
    events: Optional[List] = None,
    silent_sources: Optional[list] = None,
) -> str:
    in_issue = [i for i in items if not i.quarantined]
    quarantine = [i for i in items if i.quarantined]
    by_cat = {}
    for i in in_issue:
        by_cat.setdefault(i.category or "Прочее", 0)
        by_cat[i.category or "Прочее"] += 1

    lines = [f"📰 {newspaper_name} — утренний нерв"]
    lines.append(
        f"В номер: {len(in_issue)} · На проверку: {len(quarantine)}"
    )
    if by_cat:
        lines.append("Рубрики: " + ", ".join(f"{k} {v}" for k, v in by_cat.items()))

    top = sorted(in_issue, key=lambda x: x.priority, reverse=True)[:5]
    if top:
        lines.append("\nТоп:")
        for i, item in enumerate(top, 1):
            lines.append(f"{i}. {item.generated_headline or item.title}")

    if quarantine:
        lines.append("\nКарантин:")
        for item in quarantine[:5]:
            reason = getattr(item, "review_reason", None) or getattr(item, "quarantine_reason", "") or ""
            lines.append(f"• {(item.generated_headline or item.title)[:80]}")
            if reason:
                lines.append(f"  → {reason[:100]}")

    conflicts = []
    for ev in events or []:
        d = ev.to_dict() if hasattr(ev, "to_dict") else ev
        for c in d.get("conflicts") or []:
            conflicts.append(c.get("detail", ""))
    if conflicts:
        lines.append("\n⚠️ Конфликты фактов:")
        for c in conflicts[:3]:
            lines.append(f"• {c[:140]}")

    if silent_sources:
        lines.append("\nИсточники молчат:")
        for s in silent_sources[:5]:
            lines.append(f"• {s['source_name']} (fail×{s.get('fail_streak', 0)})")

    lines.append("\nДоска: output/editor_board_latest.html")
    return "\n".join(lines)


def send_telegram_digest(text: str, config: dict) -> Optional[str]:
    digest = config.get("digest") or {}
    if not digest.get("enabled", False):
        logger.info("Telegram-дайджест выключен (digest.enabled=false)")
        return None

    token = os.environ.get(digest.get("bot_token_env", "TELEGRAM_BOT_TOKEN")) or digest.get("bot_token")
    chat_id = os.environ.get(digest.get("chat_id_env", "TELEGRAM_CHAT_ID")) or digest.get("chat_id")
    if not token or not chat_id:
        logger.warning("Дайджест: нет TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID — пропуск")
        return None

    try:
        import requests
        url = f"https://api.telegram.org/bot{token}/sendMessage"
        # Telegram лимит ~4096
        payload = {"chat_id": chat_id, "text": text[:4000], "disable_web_page_preview": True}
        resp = requests.post(url, json=payload, timeout=20)
        resp.raise_for_status()
        logger.info("Telegram-дайджест отправлен в chat_id=%s", chat_id)
        return "ok"
    except Exception as exc:  # noqa: BLE001
        logger.error("Не удалось отправить дайджест: %s", exc)
        return None
