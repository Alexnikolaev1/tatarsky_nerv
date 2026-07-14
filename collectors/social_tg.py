"""
collectors/social_tg.py
Telegram через telethon; без токенов — ДЕМО-РЕЖИМ с помеченными данными.
"""
from __future__ import annotations

import logging
import os
from datetime import datetime, timedelta
from typing import List, Optional

from collectors.base import register
from core.news_item import NewsItem

logger = logging.getLogger("tatarsky_nerv")


def _demo_messages(channel: str, source_name: str) -> List[NewsItem]:
    now = datetime.utcnow()
    demo_texts = [
        (
            "[ДЕМО-ДАННЫЕ] В Татарске сегодня произошло небольшое возгорание "
            "сухой травы на окраине, пожарные расчёты уже на месте.",
            now - timedelta(hours=2),
            12,
            3,
            340,
        ),
        (
            "[ДЕМО-ДАННЫЕ] Жители Чановского района обсуждают ремонт дороги "
            "на трассе Р-254 у р.п. Чаны — движение временно затруднено.",
            now - timedelta(hours=5),
            28,
            7,
            510,
        ),
    ]
    items = []
    for text, pub_date, likes, reposts, views in demo_texts:
        items.append(
            NewsItem(
                title=text[:60] + "…",
                text=text,
                url=f"https://t.me/{channel}",
                source_name=source_name,
                source_type="telegram",
                published_at=pub_date,
                likes=likes,
                reposts=reposts,
                views=views,
                is_synthetic=True,
                verification_status="synthetic",
                needs_review=True,
            )
        )
    return items


def collect_telegram_channel(source_cfg: dict, config: Optional[dict] = None) -> List[NewsItem]:
    channel = source_cfg["channel"]
    source_name = source_cfg["name"]
    creds = (config or {}).get("credentials", {}) if isinstance(config, dict) else {}
    if hasattr(config, "credentials"):
        creds = config.credentials

    api_id_env = creds.get("telegram_api_id_env", "TG_API_ID")
    api_hash_env = creds.get("telegram_api_hash_env", "TG_API_HASH")
    api_id = os.environ.get(api_id_env)
    api_hash = os.environ.get(api_hash_env)

    allow_synthetic = True
    if isinstance(config, dict):
        allow_synthetic = config.get("pipeline", {}).get("allow_synthetic", False)
    elif hasattr(config, "pipeline"):
        allow_synthetic = config.pipeline.get("allow_synthetic", False)

    if not api_id or not api_hash:
        logger.warning(
            "Telegram: %s/%s не заданы — канал '%s'%s.",
            api_id_env, api_hash_env, source_name,
            " в ДЕМО-РЕЖИМЕ" if allow_synthetic else " пропущен (allow_synthetic=false)",
        )
        return _demo_messages(channel, source_name) if allow_synthetic else []

    try:
        from telethon.sync import TelegramClient  # type: ignore
    except ImportError:
        logger.warning(
            "telethon не установлен — канал '%s'%s.",
            source_name,
            " ДЕМО" if allow_synthetic else " пропущен",
        )
        return _demo_messages(channel, source_name) if allow_synthetic else []

    session_name = creds.get("telegram_session_name", "tatarsky_nerv_session")
    items: List[NewsItem] = []
    try:
        with TelegramClient(session_name, int(api_id), api_hash) as client:
            for message in client.iter_messages(channel, limit=30):
                if not message.text:
                    continue
                items.append(
                    NewsItem(
                        title=message.text.strip()[:60] + "…",
                        text=message.text.strip(),
                        url=f"https://t.me/{channel}/{message.id}",
                        source_name=source_name,
                        source_type="telegram",
                        published_at=(
                            message.date.replace(tzinfo=None) if message.date else None
                        ),
                        likes=getattr(message, "views", 0) or 0,
                        views=getattr(message, "views", 0) or 0,
                        reposts=getattr(message, "forwards", 0) or 0,
                    )
                )
    except Exception as exc:  # noqa: BLE001
        logger.error("Ошибка Telegram '%s': %s", source_name, exc)
        return _demo_messages(channel, source_name) if allow_synthetic else []

    return items


@register("telegram")
def collect_telegram_registered(source_cfg: dict, app_config=None) -> List[NewsItem]:
    cfg = app_config.raw if hasattr(app_config, "raw") else app_config
    return collect_telegram_channel(source_cfg, cfg)


def collect_all_telegram(sources: List[dict], config: dict) -> List[NewsItem]:
    all_items: List[NewsItem] = []
    for src in sources:
        try:
            all_items.extend(collect_telegram_channel(src, config))
        except Exception as exc:  # noqa: BLE001
            logger.error("Необработанная ошибка TG-сбора '%s': %s", src.get("name"), exc)
    return all_items
