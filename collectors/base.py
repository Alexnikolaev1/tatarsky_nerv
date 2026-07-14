"""
collectors/base.py
Реестр сборщиков + параллельный сбор + статусы для source health.
"""
from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Callable, Dict, List, Optional, Tuple

from core.news_item import NewsItem

logger = logging.getLogger("tatarsky_nerv")

CollectorFn = Callable[[dict, Optional[dict]], List[NewsItem]]
COLLECTORS: Dict[str, CollectorFn] = {}


def register(source_type: str):
    def decorator(fn: CollectorFn):
        COLLECTORS[source_type] = fn
        return fn
    return decorator


def _collect_one(
    source_cfg: dict, app_config: Optional[dict]
) -> Tuple[str, List[NewsItem], Optional[str], str]:
    """Возвращает (name, items, error, status) где status ∈ ok|empty|error."""
    name = source_cfg.get("name", "?")
    src_type = source_cfg.get("type")
    collector = COLLECTORS.get(src_type)
    if collector is None:
        return name, [], f"нет сборщика для type={src_type}", "error"
    try:
        items = collector(source_cfg, app_config)
        status = "ok" if items else "empty"
        return name, items, None, status
    except Exception as exc:  # noqa: BLE001
        logger.exception("Сбой сбора '%s'", name)
        return name, [], str(exc), "error"


def collect_all_parallel(
    sources: List[dict],
    app_config: Optional[dict] = None,
    max_workers: int = 6,
) -> Tuple[List[NewsItem], Dict[str, int], Dict[str, dict]]:
    """(items, {name: count}, {name: {status, error}})."""
    if not sources:
        return [], {}, {}

    workers = max(1, min(max_workers, len(sources)))
    all_items: List[NewsItem] = []
    per_source: Dict[str, int] = {}
    health: Dict[str, dict] = {}

    with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="collect") as pool:
        futures = {
            pool.submit(_collect_one, src, app_config): src for src in sources
        }
        for fut in as_completed(futures):
            name, items, err, status = fut.result()
            per_source[name] = len(items)
            health[name] = {"status": status, "error": err, "count": len(items)}
            if err:
                logger.error("Источник '%s': %s", name, err)
            else:
                logger.info("Источник '%s': собрано %d", name, len(items))
            all_items.extend(items)

    return all_items, per_source, health


def ensure_collectors_loaded() -> None:
    import collectors.official_web  # noqa: F401
    import collectors.social_tg  # noqa: F401
    import collectors.social_vk  # noqa: F401
