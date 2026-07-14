"""
core/news_item.py
Единая модель данных «новость», которая передаётся между всеми
этапами пайплайна (сборщик -> фильтры -> процессоры -> публикатор).
"""
from __future__ import annotations

import hashlib
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from typing import List, Optional


@dataclass
class NewsItem:
    title: str
    text: str
    url: str
    source_name: str
    source_type: str                      # official | telegram | vk | html
    published_at: Optional[datetime] = None
    fetched_at: datetime = field(default_factory=datetime.utcnow)

    # Заполняется фильтрами/процессорами по ходу пайплайна:
    id: str = field(default_factory=lambda: str(uuid.uuid4()))
    geo_score: float = 0.0
    matched_toponyms: List[str] = field(default_factory=list)
    is_duplicate: bool = False
    verified: bool = False
    needs_review: bool = False
    # confirmed | official | unverified | related_official | synthetic
    verification_status: str = "unverified"
    category: Optional[str] = None
    summary: Optional[str] = None
    generated_headline: Optional[str] = None
    sentiment: Optional[str] = None      # positive | neutral | negative
    virality_score: Optional[float] = None
    entities: List[str] = field(default_factory=list)
    numbers_found: List[str] = field(default_factory=list)
    priority: int = 0
    quality_score: float = 0.0
    qr_path: Optional[str] = None
    social_card_path: Optional[str] = None
    is_official_bulletin: bool = False
    is_synthetic: bool = False           # демо/заглушка — не для боевого выпуска
    quarantined: bool = False            # исключено из карточек/лида редакции
    quarantine_reason: Optional[str] = None
    review_reason: Optional[str] = None  # человекочитаемо: почему на проверку
    dispute_brief: Optional[str] = None  # разбор спора версий
    fact_ledger: Optional[dict] = None   # цифровой след
    editorial_decision: Optional[str] = None  # publish|hold|reject (если было)

    # Кластеризация: несколько источников об одном событии
    cluster_id: Optional[str] = None
    cluster_size: int = 1
    cluster_sources: List[str] = field(default_factory=list)
    cluster_members: List = field(default_factory=list, repr=False)
    related_official_title: Optional[str] = None

    # Метрики вовлечённости (соцсети) — явные поля вместо _likes/_reposts
    likes: Optional[int] = None
    reposts: Optional[int] = None
    views: Optional[int] = None

    def content_hash(self) -> str:
        """Быстрый хеш для точных дублей — грубый фильтр до эмбеддингов."""
        normalized = (self.title.strip().lower() + "|" + self.text.strip().lower())
        return hashlib.sha256(normalized.encode("utf-8")).hexdigest()

    def fingerprint(self) -> str:
        """Короткий отпечаток для дедупа внутри одного прогона
        (нормализованные первые 200 символов текста)."""
        blob = " ".join((self.title + " " + self.text).lower().split())[:200]
        return hashlib.md5(blob.encode("utf-8")).hexdigest()

    def to_dict(self) -> dict:
        d = dict(self.__dict__)
        for key in ("published_at", "fetched_at"):
            if isinstance(d.get(key), datetime):
                d[key] = d[key].isoformat()
        d.pop("_embedding", None)
        # members могут содержать циклы — только id
        members = d.pop("cluster_members", None) or []
        d["cluster_member_ids"] = [getattr(m, "id", None) for m in members]
        return d
