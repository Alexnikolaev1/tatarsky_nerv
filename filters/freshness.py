"""
filters/freshness.py
Свежесть + антиплагиат (БД за 30 дней) + дедуп внутри текущего прогона.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta
from typing import List, Optional, Set

from utils.embeddings import cosine_similarity, get_embedding

logger = logging.getLogger("tatarsky_nerv")

try:
    import dateparser
    import dateparser.search
    _HAS_DATEPARSER = True
except ImportError:
    _HAS_DATEPARSER = False
    logger.warning("dateparser не установлен — поиск дат в тексте ограничен.")


def extract_date_from_text(text: str, base_date: Optional[datetime] = None) -> Optional[datetime]:
    if not _HAS_DATEPARSER:
        return None
    settings = {
        "TIMEZONE": "Asia/Novosibirsk",
        "RETURN_AS_TIMEZONE_AWARE": False,
        "PREFER_DATES_FROM": "past",
    }
    if base_date:
        settings["RELATIVE_BASE"] = base_date
    try:
        found = dateparser.search.search_dates(text, languages=["ru"], settings=settings)
        if found:
            return found[-1][1]
    except Exception as exc:  # noqa: BLE001
        logger.debug("dateparser.search сбой: %s", exc)
    return None


def is_fresh(news_item, freshness_hours: int = 24, now: Optional[datetime] = None) -> bool:
    now = now or datetime.utcnow()
    pub_date = news_item.published_at
    if pub_date is None:
        pub_date = extract_date_from_text(news_item.text, base_date=now)
        if pub_date is None:
            logger.warning(
                "Новость '%s' (%s) без даты — needs_review, не отбрасываем.",
                news_item.title[:60], news_item.source_name,
            )
            news_item.needs_review = True
            return True
        news_item.published_at = pub_date

    age = now - pub_date
    if age > timedelta(hours=freshness_hours):
        logger.info(
            "Отброшено по свежести: '%s' (%s), возраст %.1f ч.",
            news_item.title[:60], news_item.source_name, age.total_seconds() / 3600,
        )
        return False
    # будущие даты (ошибка парсинга) — тоже needs_review
    if age < timedelta(hours=-2):
        news_item.needs_review = True
    return True


def check_duplicate(news_item, db, similarity_threshold: float = 0.88) -> bool:
    if db.exists_by_hash(news_item.content_hash()):
        logger.info("Точный дубль (по хешу): '%s'", news_item.title[:60])
        return True

    query_text = f"{news_item.title}\n{news_item.text}"
    query_emb = get_embedding(query_text)

    for _id, stored_emb in db.recent_embeddings(days=30):
        sim = cosine_similarity(query_emb, stored_emb)
        if sim > similarity_threshold:
            logger.info(
                "Семантический дубль (сходство %.3f): '%s'", sim, news_item.title[:60]
            )
            return True

    news_item._embedding = query_emb  # noqa: SLF001
    return False


def dedupe_batch(items: List, similarity_threshold: float = 0.92) -> List:
    """Убирает почти одинаковые новости внутри одного прогона
    (до сравнения с историей БД). Более строгий порог, чем ретро-клоны."""
    survivors = []
    seen_fps: Set[str] = set()
    emb_cache = []

    for item in items:
        fp = item.fingerprint()
        if fp in seen_fps:
            item.is_duplicate = True
            logger.info("Внутрипакетный дубль (fingerprint): '%s'", item.title[:60])
            continue

        query_emb = get_embedding(f"{item.title}\n{item.text}")
        is_dup = False
        for other_emb in emb_cache:
            if cosine_similarity(query_emb, other_emb) >= similarity_threshold:
                item.is_duplicate = True
                is_dup = True
                logger.info("Внутрипакетный семантический дубль: '%s'", item.title[:60])
                break
        if is_dup:
            continue

        seen_fps.add(fp)
        emb_cache.append(query_emb)
        item._embedding = query_emb  # noqa: SLF001
        survivors.append(item)
    return survivors


def apply_freshness_filter(
    items: List,
    freshness_hours: int,
    db,
    similarity_threshold: float,
    now: Optional[datetime] = None,
) -> List:
    # 1) свежесть
    fresh = [i for i in items if is_fresh(i, freshness_hours=freshness_hours, now=now)]
    # 2) дедуп внутри прогона
    batch_unique = dedupe_batch(fresh, similarity_threshold=max(similarity_threshold, 0.90))
    # 3) дедуп против истории
    survivors = []
    for item in batch_unique:
        if check_duplicate(item, db, similarity_threshold=similarity_threshold):
            item.is_duplicate = True
            continue
        survivors.append(item)
    return survivors
