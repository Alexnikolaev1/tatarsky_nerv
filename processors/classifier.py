"""
processors/classifier.py
Рубрикатор на основе ключевых слов (ТЗ п.3.5) — без обучения модели.

Правила:
  - Каждая рубрика имеет список ключевых слов (config.yaml -> categories).
  - Считаем количество совпадений на рубрику, выбираем максимум.
  - Особый случай: "Соседний рубеж" — присваивается автоматически всем
    новостям из Омской области (по признаку location_filter источника
    или по совпадению приграничных топонимов), независимо от ключевых слов.
  - Если совпадений нет вообще -> рубрика "Прочее".
"""
from __future__ import annotations

import logging
import re
from typing import Dict, List

logger = logging.getLogger("tatarsky_nerv")

OMSK_TOPONYMS = {"Калачинск", "Кормиловка", "Усть-Ишим", "Омская область", "Омск"}


def _count_keyword_hits(text: str, keywords: List[str]) -> int:
    text_lower = text.lower()
    return sum(1 for kw in keywords if kw.lower() in text_lower)


def classify(news_item, categories: Dict[str, List[str]]) -> str:
    # Приграничные новости — особый безусловный случай
    if OMSK_TOPONYMS & set(news_item.matched_toponyms):
        return "Соседний рубеж"
    if news_item.source_name and "омск" in news_item.source_name.lower():
        return "Соседний рубеж"

    full_text = f"{news_item.title}\n{news_item.text}"
    scores = {}
    for category, keywords in categories.items():
        if not keywords:
            continue
        scores[category] = _count_keyword_hits(full_text, keywords)

    if not scores or max(scores.values()) == 0:
        return "Прочее"

    best_category = max(scores, key=scores.get)
    return best_category


def apply_classification(items: List, categories: Dict[str, List[str]]) -> List:
    for item in items:
        item.category = classify(item, categories)
    return items
