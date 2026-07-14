"""
core/ranking.py
Trust-weighted рейтинг: виральность не перебивает фактчек.
"""
from __future__ import annotations

import logging
from datetime import datetime
from typing import List

logger = logging.getLogger("tatarsky_nerv")

_SOURCE_BONUS = {
    "official": 8.0,
    "html": 5.0,
    "telegram": 2.0,
    "vk": 2.0,
}

_BULLETIN_MARKERS = (
    "вступает в силу",
    "предупреждение",
    "постановление №",
    "штормовое",
    "режим чс",
    "объявлен карантин",
)


def compute_quality_score(item, now: datetime | None = None, trust: float = 0.0) -> float:
    now = now or datetime.utcnow()
    score = float(item.geo_score) * 2.0
    score += _SOURCE_BONUS.get(item.source_type, 1.0)

    # обучение на решениях редактора: trust ∈ примерно [-10; +10]
    score += max(-5.0, min(5.0, trust))

    status = getattr(item, "verification_status", None) or (
        "confirmed" if item.verified else ("unverified" if item.needs_review else "official")
    )
    if status == "confirmed":
        score += 6.0
    elif status == "official":
        score += 4.0
    elif status == "related_official":
        score += 1.0
    elif status == "synthetic":
        score -= 20.0
    elif item.needs_review:
        score -= 5.0

    if item.virality_score:
        raw = float(item.virality_score)
        if item.verified and status in ("confirmed", "official"):
            score += min(raw, 6.0)
        else:
            score += min(raw, 2.0)

    pub = item.published_at or item.fetched_at
    hours = max((now - pub).total_seconds() / 3600.0, 0.1)
    if hours <= 6:
        score += 3.0
    elif hours <= 12:
        score += 1.5
    elif hours > 20:
        score -= 1.0

    if item.sentiment == "negative" and not item.verified and item.source_type in ("telegram", "vk"):
        score -= 2.5

    if item.is_official_bulletin:
        score += 10.0

    if getattr(item, "is_synthetic", False):
        score -= 30.0

    cluster_size = getattr(item, "cluster_size", 1) or 1
    if cluster_size > 1:
        has_official = any(
            "администрац" in s.lower() or "мчс" in s.lower() or "мвд" in s.lower()
            or "правительство" in s.lower() or "суд" in s.lower()
            for s in (item.cluster_sources or [])
        )
        bonus = min((cluster_size - 1) * (3.0 if has_official else 1.5), 8.0)
        score += bonus

    if getattr(item, "quarantined", False):
        score -= 8.0

    return round(score, 2)


def detect_official_bulletin(item, official_source_names: set) -> bool:
    if item.source_name not in official_source_names:
        return False
    text_lower = f"{item.title}\n{item.text}".lower()
    return any(m in text_lower for m in _BULLETIN_MARKERS)


def apply_ranking(
    items: List,
    official_source_names: set,
    now: datetime | None = None,
    trust_map: dict | None = None,
) -> List:
    now = now or datetime.utcnow()
    trust_map = trust_map or {}
    for item in items:
        item.is_official_bulletin = detect_official_bulletin(item, official_source_names)
        trust = float(trust_map.get(item.source_name, 0.0))
        item.quality_score = compute_quality_score(item, now=now, trust=trust)
        item.priority = int(round(item.quality_score))
    items.sort(key=lambda i: (not i.quarantined, i.quality_score), reverse=True)
    logger.info(
        "Ранжирование: top-3 = %s (quarantine=%d)",
        [i.priority for i in items[:3]],
        sum(1 for i in items if i.quarantined),
    )
    return items
