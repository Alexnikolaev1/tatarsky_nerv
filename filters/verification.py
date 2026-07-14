"""
filters/verification.py
Фактчекинг соцсетей: строгие правила + история официальных новостей из БД.

Сильная сторона (не слабость «тот же прогон»):
  - подтверждение только при пересечении топонимов И сходстве ≥ порога;
  - без дат — не подтверждаем автоматически (related, не confirmed);
  - официальные источники получают статус official (доверие источнику),
    но html-газеты — тоже official-tier без «магии confirmed»;
  - дополнительно ищем подтверждение в истории БД за N дней.
"""
from __future__ import annotations

import logging
from datetime import timedelta
from typing import List, Optional

from utils.embeddings import cosine_similarity, get_embedding
from utils.ner import extract_entities

logger = logging.getLogger("tatarsky_nerv")

CONFIRMATION_SIMILARITY_THRESHOLD = 0.65
RELATED_SIMILARITY_THRESHOLD = 0.50
WINDOW_HOURS = 48


def _same_event_candidate(social_item, official_item, window_hours: int) -> bool:
    """Без обеих дат — кандидат на related, но не на confirmed (решается снаружи)."""
    if not social_item.published_at or not official_item.published_at:
        return True
    delta = abs(social_item.published_at - official_item.published_at)
    return delta <= timedelta(hours=window_hours)


def _dates_both_present_and_close(a, b, window_hours: int) -> bool:
    if not a.published_at or not b.published_at:
        return False
    return abs(a.published_at - b.published_at) <= timedelta(hours=window_hours)


def _location_ok(social_item, official_item) -> bool:
    """Жёстко: если у обоих есть топонимы — нужно пересечение.
    Если у соцсети топонимов нет — нельзя подтверждать (только related)."""
    q = set(social_item.matched_toponyms or [])
    o = set(official_item.matched_toponyms or [])
    if not q:
        return False
    if not o:
        return False
    return bool(q & o)


def verify_social_item(
    social_item,
    official_items: List,
    similarity_threshold: float = CONFIRMATION_SIMILARITY_THRESHOLD,
    history_items: Optional[List] = None,
) -> bool:
    if social_item.source_type not in ("telegram", "vk"):
        social_item.verified = True
        social_item.verification_status = "official"
        social_item.needs_review = False
        return True

    if getattr(social_item, "is_synthetic", False):
        social_item.verified = False
        social_item.needs_review = True
        social_item.verification_status = "synthetic"
        return False

    query_text = f"{social_item.title}\n{social_item.text}"
    query_emb = get_embedding(query_text)
    pool = list(official_items) + list(history_items or [])

    best_sim = 0.0
    best_related = None

    for off in pool:
        if not _same_event_candidate(social_item, off, WINDOW_HOURS):
            continue

        off_emb = getattr(off, "_embedding", None) or get_embedding(
            f"{off.title}\n{off.text}"
        )
        sim = cosine_similarity(query_emb, off_emb)
        best_sim = max(best_sim, sim)

        loc_ok = _location_ok(social_item, off)
        dates_ok = _dates_both_present_and_close(social_item, off, WINDOW_HOURS)

        # Полное подтверждение: локации + даты + высокий порог
        if loc_ok and dates_ok and sim >= similarity_threshold:
            social_item.verified = True
            social_item.needs_review = False
            social_item.verification_status = "confirmed"
            social_item.related_official_title = off.title
            logger.info(
                "Подтверждено '%s' (sim=%.2f, locs=%s): '%s'",
                off.source_name, sim,
                list(set(social_item.matched_toponyms) & set(off.matched_toponyms)),
                social_item.title[:60],
            )
            return True

        # Мягкий related: похоже, но без полного набора условий
        if sim >= RELATED_SIMILARITY_THRESHOLD and (loc_ok or dates_ok):
            if best_related is None or sim > best_related[0]:
                best_related = (sim, off)

    social_item.verified = False
    social_item.needs_review = True
    if best_related:
        social_item.verification_status = "related_official"
        social_item.related_official_title = best_related[1].title
        logger.info(
            "Смежное офиц. сообщение (sim=%.2f), не confirmed: '%s'",
            best_related[0], social_item.title[:60],
        )
    else:
        social_item.verification_status = "unverified"
        logger.info(
            "Не подтверждено (лучшее сходство %.2f): '%s'",
            best_sim, social_item.title[:60],
        )
    return False


def apply_verification(
    items: List,
    db=None,
    history_days: int = 7,
    similarity_threshold: float = CONFIRMATION_SIMILARITY_THRESHOLD,
) -> List:
    official_items = [i for i in items if i.source_type not in ("telegram", "vk")]
    social_items = [i for i in items if i.source_type in ("telegram", "vk")]

    for item in items:
        ents = extract_entities(f"{item.title}\n{item.text}")
        flat = []
        # Без «candidates» — они шумят при контроле саммари
        for key in ("locations", "persons", "organizations"):
            flat.extend(ents.get(key, []))
        # Геотопонимы уже известны — добавляем как сущности
        flat.extend(item.matched_toponyms or [])
        item.entities = list(dict.fromkeys(flat))
        item.numbers_found = ents.get("numbers", [])

        if item.source_type not in ("telegram", "vk") and not item.is_synthetic:
            item.verified = True
            item.verification_status = "official"

    history_items = []
    if db is not None and history_days > 0 and social_items:
        try:
            history_items = db.recent_official_proxies(days=history_days)
        except Exception as exc:  # noqa: BLE001
            logger.debug("История БД для фактчека недоступна: %s", exc)

    for social in social_items:
        verify_social_item(
            social,
            official_items,
            similarity_threshold=similarity_threshold,
            history_items=history_items,
        )

    return items
