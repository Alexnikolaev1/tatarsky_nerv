"""
collectors/social_vk.py
VK-паблики через vk_api; без токена — ДЕМО-РЕЖИМ.
"""
from __future__ import annotations

import logging
import os
from datetime import datetime, timedelta
from typing import List, Optional

from collectors.base import register
from core.news_item import NewsItem

logger = logging.getLogger("tatarsky_nerv")


def _demo_posts(group_id: str, source_name: str) -> List[NewsItem]:
    now = datetime.utcnow()
    return [
        NewsItem(
            title="[ДЕМО-ДАННЫЕ] В Усть-Таркском районе фермеры завершили уборку урожая",
            text=(
                "[ДЕМО-ДАННЫЕ] В Усть-Таркском районе фермеры сообщают о завершении "
                "уборки зерновых на площади около 1200 га, урожайность выше прошлогодней."
            ),
            url=f"https://vk.com/{group_id}",
            source_name=source_name,
            source_type="vk",
            published_at=now - timedelta(hours=6),
            likes=45,
            reposts=8,
            views=1200,
            is_synthetic=True,
            verification_status="synthetic",
            needs_review=True,
        )
    ]


def collect_vk_group(source_cfg: dict, config: Optional[dict] = None) -> List[NewsItem]:
    group_id = source_cfg["group_id"]
    source_name = source_cfg["name"]
    creds = (config or {}).get("credentials", {}) if isinstance(config, dict) else {}
    if hasattr(config, "credentials"):
        creds = config.credentials

    token_env = creds.get("vk_token_env", "VK_TOKEN")
    token = os.environ.get(token_env)

    allow_synthetic = True
    if isinstance(config, dict):
        allow_synthetic = config.get("pipeline", {}).get("allow_synthetic", False)
    elif hasattr(config, "pipeline"):
        allow_synthetic = config.pipeline.get("allow_synthetic", False)

    if not token:
        logger.warning(
            "VK: %s не задана — группа '%s'%s.",
            token_env, source_name,
            " ДЕМО" if allow_synthetic else " пропущена (allow_synthetic=false)",
        )
        return _demo_posts(group_id, source_name) if allow_synthetic else []

    try:
        import vk_api  # type: ignore
    except ImportError:
        logger.warning(
            "vk_api не установлен — группа '%s'%s.",
            source_name, " ДЕМО" if allow_synthetic else " пропущена",
        )
        return _demo_posts(group_id, source_name) if allow_synthetic else []

    items: List[NewsItem] = []
    try:
        session = vk_api.VkApi(token=token)
        api = session.get_api()
        response = api.wall.get(domain=group_id, count=30)
        for post in response.get("items", []):
            text = post.get("text", "").strip()
            if not text:
                continue
            pub_date = (
                datetime.utcfromtimestamp(post["date"]) if post.get("date") else None
            )
            items.append(
                NewsItem(
                    title=text[:60] + "…",
                    text=text,
                    url=(
                        f"https://vk.com/{group_id}"
                        f"?w=wall{post.get('owner_id')}_{post.get('id')}"
                    ),
                    source_name=source_name,
                    source_type="vk",
                    published_at=pub_date,
                    likes=post.get("likes", {}).get("count", 0),
                    reposts=post.get("reposts", {}).get("count", 0),
                    views=post.get("views", {}).get("count", 0),
                )
            )
    except Exception as exc:  # noqa: BLE001
        logger.error("Ошибка VK '%s': %s", source_name, exc)
        return _demo_posts(group_id, source_name) if allow_synthetic else []

    return items


@register("vk")
def collect_vk_registered(source_cfg: dict, app_config=None) -> List[NewsItem]:
    cfg = app_config.raw if hasattr(app_config, "raw") else app_config
    return collect_vk_group(source_cfg, cfg)


def collect_all_vk(sources: List[dict], config: dict) -> List[NewsItem]:
    all_items: List[NewsItem] = []
    for src in sources:
        try:
            all_items.extend(collect_vk_group(src, config))
        except Exception as exc:  # noqa: BLE001
            logger.error("Необработанная ошибка VK-сбора '%s': %s", src.get("name"), exc)
    return all_items
