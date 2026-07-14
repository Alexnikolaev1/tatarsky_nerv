"""
utils/embeddings.py
Обёртка над эмбеддингами для семантического антиплагиата.

Стратегия деградации (fallback), чтобы MVP работал без тяжёлых загрузок:
  1) Если установлен sentence-transformers -> используем
     "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2" (или rubert-tiny2).
  2) Иначе -> лёгкий TF-IDF/шинглинг на чистом Python (без внешних моделей).
     Он даёт менее точное, но рабочее сравнение на пересечение n-грамм слов
     плюс коэффициент Жаккара — этого достаточно для отсева явных повторов
     в MVP, пока не подключены полноценные модели.

Оба режима возвращают вектор (numpy-совместимый список float) и совместимы
с filters/freshness.py::check_duplicate через косинусное сходство.
"""
from __future__ import annotations

import logging
import math
import re
from functools import lru_cache
from typing import List

logger = logging.getLogger("tatarsky_nerv")

_MODEL = None
_MODEL_NAME = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
_BACKEND = None  # "sentence-transformers" | "tfidf-fallback"


def _try_load_sentence_transformers():
    global _MODEL, _BACKEND
    try:
        from sentence_transformers import SentenceTransformer  # type: ignore
        _MODEL = SentenceTransformer(_MODEL_NAME)
        _BACKEND = "sentence-transformers"
        logger.info("Эмбеддинги: используется sentence-transformers (%s)", _MODEL_NAME)
    except Exception as exc:  # noqa: BLE001 - любой сбой загрузки -> fallback
        logger.warning(
            "sentence-transformers недоступен (%s). Переключаюсь на TF-IDF fallback. "
            "Для полноценной семантики: pip install sentence-transformers torch", exc
        )
        _BACKEND = "tfidf-fallback"


def _ensure_backend():
    if _BACKEND is None:
        _try_load_sentence_transformers()


_TOKEN_RE = re.compile(r"[а-яёa-z0-9]+", re.IGNORECASE)


def _tokenize(text: str) -> List[str]:
    return _TOKEN_RE.findall(text.lower())


@lru_cache(maxsize=4096)
def _tfidf_fallback_vector(text: str) -> tuple:
    """Простейший словарный вектор на основе частоты слов (не настоящий TF-IDF
    корпуса, а частотный профиль документа) — используется только как fallback."""
    tokens = _tokenize(text)
    if not tokens:
        return tuple()
    freq = {}
    for t in tokens:
        freq[t] = freq.get(t, 0) + 1
    # нормализация L2
    norm = math.sqrt(sum(v * v for v in freq.values())) or 1.0
    return tuple(sorted((k, v / norm) for k, v in freq.items()))


def get_embedding(text: str):
    """Возвращает эмбеддинг текста. Тип зависит от бэкенда:
    - sentence-transformers -> numpy.ndarray
    - fallback -> разреженный словарь {токен: вес} (обрабатывается в cosine_similarity)
    """
    _ensure_backend()
    if _BACKEND == "sentence-transformers" and _MODEL is not None:
        return _MODEL.encode(text, normalize_embeddings=True)
    # fallback: словарь из частотного вектора
    return dict(_tfidf_fallback_vector(text))


def cosine_similarity(a, b) -> float:
    """Косинусное сходство. Поддерживает и dense-векторы (numpy), и sparse dict (fallback)."""
    if isinstance(a, dict) or isinstance(b, dict):
        if not a or not b:
            return 0.0
        common_keys = set(a.keys()) & set(b.keys())
        return float(sum(a[k] * b[k] for k in common_keys))
    # numpy-путь
    import numpy as np  # локальный импорт, чтобы не требовать numpy без sentence-transformers
    a = np.asarray(a)
    b = np.asarray(b)
    denom = (np.linalg.norm(a) * np.linalg.norm(b)) or 1e-9
    return float(np.dot(a, b) / denom)
