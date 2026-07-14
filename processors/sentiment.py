"""
processors/sentiment.py
Тональность (ТЗ п.3.6) + прогноз виральности для соцсетей.

Fallback-стратегия: словарный (лексиконный) анализ тональности, если
transformer-модель rubert-tiny-sentiment недоступна. Лексикон компактный
и специализирован под новостную лексику района (не претендует на
универсальность — это осознанное упрощение для MVP).
"""
from __future__ import annotations

import logging
from typing import List, Optional

logger = logging.getLogger("tatarsky_nerv")

_MODEL = None
_BACKEND = None

_POSITIVE_WORDS = {
    "спас", "спасли", "победа", "награжд", "юбилей", "рекорд", "помощь",
    "восстановил", "открыт", "поздравля", "успешно", "урожай собран",
    "волонтёр", "благодарность", "рад", "гордимся",
}
_NEGATIVE_WORDS = {
    "погиб", "убийств", "пожар", "авария", "дтп", "пострадал", "приговор",
    "украл", "кража", "паводок", "ущерб", "трагед", "разрушен", "чрезвычайн",
    "задержан", "обвиня",
}


def _try_load_transformer_sentiment():
    global _MODEL, _BACKEND
    try:
        from transformers import pipeline  # type: ignore
        _MODEL = pipeline("sentiment-analysis", model="cointegrated/rubert-tiny-sentiment-balanced")
        _BACKEND = "transformer"
        logger.info("Тональность: используется rubert-tiny-sentiment-balanced")
    except Exception as exc:  # noqa: BLE001
        logger.warning(
            "Transformer-модель тональности недоступна (%s). Использую лексиконный fallback.",
            exc,
        )
        _BACKEND = "lexicon-fallback"


def _ensure_backend():
    if _BACKEND is None:
        _try_load_transformer_sentiment()


def _lexicon_sentiment(text: str) -> str:
    text_lower = text.lower()
    pos = sum(1 for w in _POSITIVE_WORDS if w in text_lower)
    neg = sum(1 for w in _NEGATIVE_WORDS if w in text_lower)
    if neg > pos:
        return "negative"
    if pos > neg:
        return "positive"
    return "neutral"


def analyze_sentiment(text: str) -> str:
    _ensure_backend()
    if _BACKEND == "transformer" and _MODEL is not None:
        try:
            result = _MODEL(text[:512])[0]
            label = result.get("label", "").lower()
            if "neg" in label:
                return "negative"
            if "pos" in label:
                return "positive"
            return "neutral"
        except Exception as exc:  # noqa: BLE001
            logger.warning("Сбой transformer-модели тональности (%s), fallback.", exc)
    return _lexicon_sentiment(text)


def compute_virality(likes: int, reposts: int, hours_since_publication: float) -> float:
    """(лайки + репосты) / часы_с_публикации, с защитой от деления на ноль."""
    hours = max(hours_since_publication, 0.5)
    return (likes + reposts) / hours


def apply_sentiment_and_virality(items: List) -> List:
    from datetime import datetime

    for item in items:
        item.sentiment = analyze_sentiment(f"{item.title}\n{item.text}")
        likes = item.likes if item.likes is not None else getattr(item, "_likes", None)
        reposts = item.reposts if item.reposts is not None else getattr(item, "_reposts", None)
        if item.source_type in ("telegram", "vk") and likes is not None and reposts is not None:
            hours = (
                datetime.utcnow() - (item.published_at or item.fetched_at)
            ).total_seconds() / 3600
            item.virality_score = compute_virality(int(likes), int(reposts), hours)
    return items


def negativity_ratio(items: List) -> float:
    if not items:
        return 0.0
    negative = sum(1 for i in items if i.sentiment == "negative")
    return negative / len(items)
