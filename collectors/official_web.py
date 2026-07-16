"""
collectors/official_web.py
Сборщики для официальных сайтов: RSS, HTML и заглушка sudrf.

Регистрируются в collectors.base через @register — оркестратор вызывает
их по type из конфига, без жёсткой привязки к именам функций.
"""
from __future__ import annotations

import logging
from datetime import datetime
from typing import List, Optional
from urllib.parse import urljoin

from bs4 import BeautifulSoup

from collectors.base import register
from core.http import get_http
from core.news_item import NewsItem

logger = logging.getLogger("tatarsky_nerv")


def collect_rss(source_cfg: dict) -> List[NewsItem]:
    import feedparser

    items: List[NewsItem] = []
    url = source_cfg["url"]
    try:
        # Скачиваем через наш HTTP-клиент (ретраи/SSL), затем парсим
        try:
            raw = get_http().get(url).content
            feed = feedparser.parse(raw)
        except Exception:
            feed = feedparser.parse(url)

        for entry in feed.entries:
            published = None
            if getattr(entry, "published_parsed", None):
                published = datetime(*entry.published_parsed[:6])
            items.append(
                NewsItem(
                    title=entry.get("title", "").strip(),
                    text=(entry.get("summary", "") or entry.get("description", "")).strip(),
                    url=entry.get("link", url),
                    source_name=source_cfg["name"],
                    source_type="official",
                    published_at=published,
                )
            )
    except Exception as exc:  # noqa: BLE001
        logger.error("Ошибка RSS-сбора '%s': %s", source_cfg["name"], exc)

    # Многие «RSS» госпорталов отдают HTML-страницу — fallback
    if not items:
        logger.warning(
            "RSS '%s' пуст/невалиден — пробуем HTML-парсер для %s",
            source_cfg["name"],
            url,
        )
        html_cfg = dict(source_cfg)
        html_cfg["type"] = "html"
        return collect_html(html_cfg)
    return items


def collect_html(source_cfg: dict) -> List[NewsItem]:
    """Сначала сайт-адаптер, затем общий HTML-парсер, затем догрузка body."""
    try:
        from collectors.sites import try_site_adapters
        adapted = try_site_adapters(source_cfg)
        if adapted:
            try:
                from collectors.sites.enrich import enrich_items
                enrich_items(adapted, max_per_source=int(source_cfg.get("enrich_limit", 2)))
            except Exception as exc:  # noqa: BLE001
                logger.debug("enrich adapted: %s", exc)
            return adapted
    except Exception as exc:  # noqa: BLE001
        logger.debug("site adapters: %s", exc)

    items: List[NewsItem] = []
    selectors = source_cfg.get("selectors", {})
    list_sel = selectors.get(
        "list", "article, .news-item, .news-list__item, li.news"
    )
    title_sel = selectors.get("title", "h1, h2, h3, .title, a")
    link_sel = selectors.get("link", "a[href]")

    try:
        resp = get_http().get(source_cfg["url"])
        soup = BeautifulSoup(resp.text, "lxml")

        candidates = soup.select(list_sel)
        if not candidates:
            candidates = soup.select("a[href*='news']")

        seen_urls = set()
        for node in candidates[:50]:
            title_tag = node.select_one(title_sel) or node
            title = title_tag.get_text(strip=True)
            if not title or len(title) < 8:
                continue

            link_tag = node.select_one(link_sel) or (node if node.name == "a" else None)
            link = link_tag["href"] if link_tag and link_tag.has_attr("href") else source_cfg["url"]
            if link.startswith("/"):
                link = urljoin(source_cfg["url"], link)
            if link in seen_urls:
                continue
            seen_urls.add(link)

            text = node.get_text(" ", strip=True)
            meta_date = _extract_meta_date(soup, node)

            loc_filter = source_cfg.get("location_filter") or []
            if loc_filter:
                blob = f"{title} {text}".lower()
                if not any(loc.lower() in blob for loc in loc_filter):
                    continue

            items.append(
                NewsItem(
                    title=title,
                    text=text,
                    url=link,
                    source_name=source_cfg["name"],
                    source_type=source_cfg.get("as_type", "official"),
                    published_at=meta_date,
                )
            )
    except Exception as exc:  # noqa: BLE001
        logger.error("Ошибка HTML-сбора '%s': %s", source_cfg["name"], exc)
    if items:
        try:
            from collectors.sites.enrich import enrich_items
            enrich_items(items, max_per_source=int(source_cfg.get("enrich_limit", 2)))
        except Exception as exc:  # noqa: BLE001
            logger.debug("enrich html: %s", exc)
    return items


def _extract_meta_date(soup: BeautifulSoup, node) -> Optional[datetime]:
    for prop in ("article:published_time", "og:published_time"):
        tag = soup.find("meta", attrs={"property": prop})
        if tag and tag.get("content"):
            try:
                return datetime.fromisoformat(
                    tag["content"].replace("Z", "+00:00")
                ).replace(tzinfo=None)
            except ValueError:
                continue
    time_tag = node.select_one("time[datetime]")
    if time_tag and time_tag.get("datetime"):
        try:
            return datetime.fromisoformat(
                time_tag["datetime"].replace("Z", "+00:00")
            ).replace(tzinfo=None)
        except ValueError:
            pass
    return None


def collect_sudrf(source_cfg: dict) -> List[NewsItem]:
    """Заглушка ГАС «Правосудие». По умолчанию выключена (enabled: false)."""
    if not source_cfg.get("enabled", False):
        logger.info(
            "collect_sudrf: источник '%s' выключен (enabled=false).",
            source_cfg["name"],
        )
        return []
    logger.warning(
        "collect_sudrf: ЗАГЛУШКА с тестовыми данными для '%s' (is_synthetic).",
        source_cfg["name"],
    )
    now = datetime.utcnow()
    return [
        NewsItem(
            title="[ТЕСТОВЫЕ ДАННЫЕ] Рассмотрено дело в Татарском районном суде",
            text=(
                "[ТЕСТОВЫЕ ДАННЫЕ, ТРЕБУЕТ ЗАМЕНЫ НА РЕАЛЬНЫЙ ПАРСИНГ] "
                "Татарский районный суд рассмотрел административное дело. "
                "Подробности решения будут опубликованы после вступления в силу."
            ),
            url=source_cfg["url"],
            source_name=source_cfg["name"],
            source_type="official",
            published_at=now,
            is_synthetic=True,
            verification_status="synthetic",
            needs_review=True,
        )
    ]


@register("rss")
def collect_rss_registered(source_cfg: dict, _app_config=None) -> List[NewsItem]:
    return collect_rss(source_cfg)


@register("html")
def collect_html_registered(source_cfg: dict, _app_config=None) -> List[NewsItem]:
    return collect_html(source_cfg)


@register("sudrf")
def collect_sudrf_registered(source_cfg: dict, _app_config=None) -> List[NewsItem]:
    return collect_sudrf(source_cfg)


# Обратная совместимость со старым оркестратором
def collect_official_source(source_cfg: dict) -> List[NewsItem]:
    src_type = source_cfg.get("type")
    if src_type == "rss":
        return collect_rss(source_cfg)
    if src_type == "html":
        return collect_html(source_cfg)
    if src_type == "sudrf":
        return collect_sudrf(source_cfg)
    logger.warning("Неизвестный тип официального источника: %s", src_type)
    return []


def collect_all_official(sources: List[dict]) -> List[NewsItem]:
    all_items: List[NewsItem] = []
    for src in sources:
        try:
            all_items.extend(collect_official_source(src))
        except Exception as exc:  # noqa: BLE001
            logger.error("Необработанная ошибка сбора '%s': %s", src.get("name"), exc)
    return all_items
