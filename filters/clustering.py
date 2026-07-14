"""
filters/clustering.py
Кластеризация новостей об одном событии из разных источников.

Алгоритм (лёгкий, без ML-обучения):
  1. Сортируем по времени публикации.
  2. Для каждой новости ищем ближайший уже открытый кластер:
     - пересечение топонимов ИЛИ даты ± window_hours,
     - косинусное сходство текста ≥ порога.
  3. В кластере оставляем «лидера» (лучший source_type + длиннее текст),
     остальные помечаем как дубли кластера и не идут в DOCX отдельно,
     но увеличивают cluster_size лидера (буст рейтинга).

Так редактор видит одну карточку события с пометкой «N источников»,
а не три почти одинаковых абзаца.
"""
from __future__ import annotations

import logging
import uuid
from datetime import timedelta
from typing import List, Optional, Tuple

from utils.embeddings import cosine_similarity, get_embedding

logger = logging.getLogger("tatarsky_nerv")

_SOURCE_RANK = {"official": 3, "html": 2, "telegram": 1, "vk": 1}


def _time_close(a, b, window_hours: int) -> bool:
    if not a.published_at or not b.published_at:
        return True
    return abs(a.published_at - b.published_at) <= timedelta(hours=window_hours)


def _location_overlap(a, b) -> bool:
    sa, sb = set(a.matched_toponyms), set(b.matched_toponyms)
    if not sa or not sb:
        return True  # без гео — полагаемся на текст
    return bool(sa & sb)


def _prefer_leader(a, b) -> bool:
    """True, если a лучше b как представитель кластера."""
    ra = _SOURCE_RANK.get(a.source_type, 0)
    rb = _SOURCE_RANK.get(b.source_type, 0)
    if ra != rb:
        return ra > rb
    if a.verified != b.verified:
        return a.verified
    return len(a.text) >= len(b.text)


def cluster_events(
    items: List,
    similarity_threshold: float = 0.72,
    window_hours: int = 36,
) -> Tuple[List, int]:
    """Возвращает (лидеры_кластеров, число_слияний)."""
    if len(items) <= 1:
        for item in items:
            item.cluster_id = item.cluster_id or str(uuid.uuid4())
            item.cluster_size = 1
            item.cluster_sources = [item.source_name]
            item.cluster_members = [item]
        return items, 0

    # кэш эмбеддингов
    emb_cache = {}
    for item in items:
        emb_cache[item.id] = get_embedding(f"{item.title}\n{item.text}")

    # кластеры: cluster_id -> list of items
    clusters: List[List] = []
    cluster_embs: List[object] = []  # эмбеддинг лидера/центроида-прокси

    sorted_items = sorted(
        items,
        key=lambda i: i.published_at or i.fetched_at,
    )

    merges = 0
    for item in sorted_items:
        q_emb = emb_cache[item.id]
        best_idx: Optional[int] = None
        best_sim = 0.0

        for idx, cluster in enumerate(clusters):
            leader = cluster[0]
            if not _time_close(item, leader, window_hours):
                continue
            if not _location_overlap(item, leader):
                continue
            sim = cosine_similarity(q_emb, cluster_embs[idx])
            if sim >= similarity_threshold and sim > best_sim:
                best_sim = sim
                best_idx = idx

        if best_idx is None:
            item.cluster_id = str(uuid.uuid4())
            clusters.append([item])
            cluster_embs.append(q_emb)
        else:
            merges += 1
            cluster = clusters[best_idx]
            leader = cluster[0]
            item.cluster_id = leader.cluster_id
            if _prefer_leader(item, leader):
                cluster.insert(0, item)
                cluster_embs[best_idx] = emb_cache[item.id]
            else:
                cluster.append(item)

    leaders = []
    for cluster in clusters:
        leader = cluster[0]
        leader.cluster_size = len(cluster)
        leader.cluster_sources = list(dict.fromkeys(i.source_name for i in cluster))
        leader.cluster_members = list(cluster)  # полная карточка события

        official_peers = [
            i for i in cluster
            if i.source_type == "official" and not getattr(i, "is_synthetic", False)
        ]
        if (
            official_peers
            and leader.source_type in ("telegram", "vk")
            and not getattr(leader, "is_synthetic", False)
            and set(leader.matched_toponyms or []) & set(official_peers[0].matched_toponyms or [])
        ):
            if not leader.verified:
                leader.verification_status = "related_official"
                leader.related_official_title = official_peers[0].title
                leader.needs_review = True
        elif leader.source_type == "official" and not leader.is_synthetic:
            leader.verified = True
            leader.verification_status = "official"
            leader.needs_review = False

        leaders.append(leader)
        if len(cluster) > 1:
            logger.info(
                "Кластер (%d ист.): '%s' ← %s",
                len(cluster),
                (leader.generated_headline or leader.title)[:50],
                ", ".join(leader.cluster_sources),
            )

    logger.info(
        "Кластеризация: %d новостей → %d событий (слияний: %d)",
        len(items), len(leaders), merges,
    )
    return leaders, merges


def apply_clustering(items: List, similarity_threshold: float = 0.72) -> List:
    leaders, _ = cluster_events(items, similarity_threshold=similarity_threshold)
    return leaders
