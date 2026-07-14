"""
collectors/sites/__init__.py
Боевые адаптеры официальных источников округа + реестр.
"""
from __future__ import annotations

import logging
from datetime import datetime
from typing import Callable, List, Optional
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup

from core.http import get_http
from core.news_item import NewsItem

logger = logging.getLogger("tatarsky_nerv")

SiteAdapter = Callable[[dict], Optional[List[NewsItem]]]


def _parse_dt(raw: Optional[str]) -> Optional[datetime]:
    if not raw:
        return None
    raw = raw.strip().replace("Z", "")
    for fmt in (
        "%Y-%m-%dT%H:%M:%S%z",
        "%Y-%m-%dT%H:%M:%S",
        "%Y-%m-%d %H:%M:%S",
        "%d.%m.%Y %H:%M",
        "%d.%m.%Y",
        "%Y-%m-%d",
    ):
        try:
            chunk = raw[:len("2026-07-14T12:00:00")]
            if "%z" in fmt and ("+" in raw or raw.count("-") > 2):
                chunk = raw[:25]
            dt = datetime.strptime(chunk if "%z" not in fmt else raw[:25], fmt.replace("%z", ""))
            return dt.replace(tzinfo=None)
        except ValueError:
            continue
    try:
        import dateparser
        dt = dateparser.parse(raw, languages=["ru"])
        if dt:
            return dt.replace(tzinfo=None)
    except Exception:  # noqa: BLE001
        pass
    return None


def _host_matches(url: str, *needles: str) -> bool:
    host = urlparse(url).netloc.lower()
    return any(n in host for n in needles)


def _mk(source_cfg, title, text, link, pub) -> NewsItem:
    return NewsItem(
        title=(title or "")[:220].strip(),
        text=(text or title or "")[:2500].strip(),
        url=link,
        source_name=source_cfg["name"],
        source_type=source_cfg.get("as_type", "official"),
        published_at=pub,
    )


def adapt_mchs54(source_cfg: dict) -> Optional[List[NewsItem]]:
    url = source_cfg.get("url", "")
    if not _host_matches(url, "mchs.gov.ru"):
        return None
    try:
        resp = get_http().get(url)
        soup = BeautifulSoup(resp.text, "lxml")
        items: List[NewsItem] = []
        nodes = soup.select(
            ".public__item, .press-list__item, .news-list__item, "
            ".list-item, article, .news-item, .card"
        )
        if not nodes:
            nodes = soup.select("a[href*='/deyatelnost/'], a[href*='press'], a[href*='operativ']")
        seen = set()
        for node in nodes[:45]:
            a = node if node.name == "a" else node.select_one("a[href]")
            if not a or not a.get("href"):
                continue
            link = urljoin(url, a["href"])
            if link in seen or link.rstrip("/") == url.rstrip("/"):
                continue
            seen.add(link)
            title = a.get_text(" ", strip=True)
            if len(title) < 12:
                continue
            time_el = node.select_one("time, .date, .public__date, .news-date, .press-list__date")
            pub = _parse_dt(
                (time_el.get("datetime") if time_el else None)
                or (time_el.get_text(" ", strip=True) if time_el else None)
            )
            text = node.get_text(" ", strip=True)
            items.append(_mk(source_cfg, title, text, link, pub))
        if items:
            logger.info("Адаптер MCHS54: %d", len(items))
            return items
    except Exception as exc:  # noqa: BLE001
        logger.warning("Адаптер MCHS54: %s", exc)
    return None


def adapt_nso_district(source_cfg: dict) -> Optional[List[NewsItem]]:
    url = source_cfg.get("url", "")
    host = urlparse(url).netloc.lower()
    district_hosts = ("tatarsk.nso.ru", "chany.nso.ru", "ust-tarka.nso.ru")
    if not any(h in host for h in district_hosts):
        # общий nso.ru/news HTML (не RSS)
        if not ("nso.ru" in host and "/news" in url and "rss" not in url.lower()):
            return None
    try:
        resp = get_http().get(url)
        soup = BeautifulSoup(resp.text, "lxml")
        items: List[NewsItem] = []
        nodes = soup.select(
            ".views-row, .node--type-article, article.node, "
            ".view-content .views-row, .news-teaser, .field-content"
        )
        if not nodes:
            nodes = soup.select("article, .news-item, li.views-row")
        seen = set()
        for node in nodes[:45]:
            a = node.select_one("h2 a, h3 a, .field-title a, a[href*='/node/'], a[href*='/news/']") or node.select_one("a[href]")
            if not a or not a.get("href"):
                continue
            link = urljoin(url, a["href"])
            if link in seen or "javascript" in link or link.endswith("#"):
                continue
            seen.add(link)
            title = a.get_text(" ", strip=True)
            if len(title) < 8:
                continue
            date_el = node.select_one(
                "time, .date, .field--name-created, span.date-display-single, .datetime"
            )
            pub = None
            if date_el:
                pub = _parse_dt(date_el.get("datetime") or date_el.get_text(" ", strip=True))
            teaser = node.select_one(".field--name-body, .field-content p, p")
            text = teaser.get_text(" ", strip=True) if teaser else node.get_text(" ", strip=True)
            items.append(_mk(source_cfg, title, text, link, pub))
        if items:
            logger.info("Адаптер NSO (%s): %d", source_cfg["name"], len(items))
            return items
    except Exception as exc:  # noqa: BLE001
        logger.warning("Адаптер NSO (%s): %s", source_cfg.get("name"), exc)
    return None


def adapt_mvd54(source_cfg: dict) -> Optional[List[NewsItem]]:
    url = source_cfg.get("url", "")
    name_l = source_cfg.get("name", "").lower()
    host = urlparse(url).netloc.lower()
    if not ("мвд" in name_l or "mvd" in host or "xn--b1aew" in host or "мвд.рф" in url):
        return None
    try:
        resp = get_http().get(url)
        soup = BeautifulSoup(resp.text, "lxml")
        items: List[NewsItem] = []
        nodes = soup.select(".sl-item, .news-item, article, .list-item, .cv-item, .b-news__item")
        if not nodes:
            nodes = soup.select("a[href*='news'], a[href*='item'], a[href*='News']")
        seen = set()
        for node in nodes[:40]:
            a = node if node.name == "a" else node.select_one("a[href]")
            if not a:
                continue
            link = urljoin(url, a.get("href", ""))
            if not link or link in seen:
                continue
            seen.add(link)
            title = a.get_text(" ", strip=True)
            if len(title) < 10:
                continue
            text = node.get_text(" ", strip=True)
            date_el = node.select_one("time, .date, .sl-item__date")
            pub = _parse_dt(
                (date_el.get("datetime") if date_el else None)
                or (date_el.get_text(" ", strip=True) if date_el else None)
            )
            items.append(_mk(source_cfg, title, text, link, pub))
        if items:
            logger.info("Адаптер МВД54: %d", len(items))
            return items
    except Exception as exc:  # noqa: BLE001
        logger.warning("Адаптер МВД54: %s", exc)
    return None


def adapt_omsk_portal(source_cfg: dict) -> Optional[List[NewsItem]]:
    url = source_cfg.get("url", "")
    if not _host_matches(url, "omskportal.ru", "omsk"):
        if "омск" not in source_cfg.get("name", "").lower():
            return None
    try:
        # SSL на госportalах иногда кривой — пробуем verify, потом без
        http = get_http()
        try:
            resp = http.get(url)
        except Exception:
            resp = http.session.get(url, timeout=http.timeout, verify=False)
        soup = BeautifulSoup(resp.text, "lxml")
        items: List[NewsItem] = []
        nodes = soup.select("article, .news-item, .news__item, .list-item, .b-news-item")
        if not nodes:
            nodes = soup.select("a[href*='news']")
        loc_filter = [x.lower() for x in (source_cfg.get("location_filter") or [])]
        seen = set()
        for node in nodes[:50]:
            a = node if node.name == "a" else node.select_one("a[href]")
            if not a:
                continue
            link = urljoin(url, a.get("href", ""))
            if link in seen:
                continue
            seen.add(link)
            title = a.get_text(" ", strip=True)
            text = node.get_text(" ", strip=True)
            blob = f"{title} {text}".lower()
            if loc_filter and not any(loc in blob for loc in loc_filter):
                continue
            if len(title) < 10:
                continue
            items.append(_mk(source_cfg, title, text, link, None))
        if items:
            logger.info("Адаптер Omsk portal: %d", len(items))
            return items
    except Exception as exc:  # noqa: BLE001
        logger.warning("Адаптер Omsk: %s", exc)
    return None


ADAPTERS: List[SiteAdapter] = [
    adapt_mchs54,
    adapt_nso_district,
    adapt_mvd54,
    adapt_omsk_portal,
]


def try_site_adapters(source_cfg: dict) -> Optional[List[NewsItem]]:
    for adapter in ADAPTERS:
        try:
            result = adapter(source_cfg)
            if result:
                return result
        except Exception as exc:  # noqa: BLE001
            logger.debug("%s: %s", adapter.__name__, exc)
    return None
