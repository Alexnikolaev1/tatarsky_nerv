"""
collectors/sites/enrich.py
Догрузка полного текста статьи по URL (для качественных саммари/фактчека).
Ограничение: не больше N статей за источник, с таймаутом.
"""
from __future__ import annotations

import logging
from typing import List, Optional

from bs4 import BeautifulSoup

from core.http import get_http

logger = logging.getLogger("tatarsky_nerv")


def enrich_article_text(item, max_chars: int = 4000) -> bool:
    """Подтягивает body со страницы новости. True, если текст увеличился."""
    url = getattr(item, "url", None) or ""
    if not url.startswith("http"):
        return False
    try:
        resp = get_http().get(url)
        soup = BeautifulSoup(resp.text, "lxml")
        for tag in soup(["script", "style", "nav", "footer", "header", "aside"]):
            tag.decompose()
        node = (
            soup.select_one(
                "article .field--name-body, article .content, .node__content, "
                ".news-detail, .detail-text, .article-body, .press__text, "
                "article, .content-body, .field-item"
            )
            or soup.select_one("main")
        )
        if not node:
            return False
        text = " ".join(node.get_text(" ", strip=True).split())
        if len(text) < 80:
            return False
        if len(text) > len(item.text or ""):
            item.text = text[:max_chars]
            # дата со страницы
            time_el = soup.select_one("time[datetime], meta[property='article:published_time']")
            if time_el and not item.published_at:
                raw = time_el.get("datetime") or time_el.get("content")
                if raw:
                    try:
                        from collectors.sites import _parse_dt
                        item.published_at = _parse_dt(raw)
                    except Exception:  # noqa: BLE001
                        pass
            return True
    except Exception as exc:  # noqa: BLE001
        logger.debug("enrich %s: %s", url[:60], exc)
    return False


def enrich_items(items: List, max_per_source: int = 8) -> List:
    """Обогащает первые N новостей каждого источника полным текстом."""
    counts = {}
    for item in items:
        if item.source_type not in ("official", "html"):
            continue
        src = item.source_name
        if counts.get(src, 0) >= max_per_source:
            continue
        if enrich_article_text(item):
            counts[src] = counts.get(src, 0) + 1
    if counts:
        logger.info("Догружены полные тексты: %s", counts)
    return items
