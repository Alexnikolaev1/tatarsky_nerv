"""
utils/ner.py
Извлечение именованных сущностей (локации, даты, персоны, числа/факты).

Fallback-стратегия: spaCy (ru_core_news_lg) даёт наилучшее качество, но
требует загрузки модели (~500 МБ) и торч-зависимостей. Если модель
недоступна, используется лёгкий regex-based экстрактор:
  - числа и величины (для инфографики и заголовков),
  - капитализированные словосочетания как кандидаты в топонимы/персоны,
  - даты через dateparser.search (см. filters/freshness.py).

Это соответствует требованию ТЗ о "fallback-стратегиях", когда тяжёлые
модели недоступны в окружении.
"""
from __future__ import annotations

import logging
import re
from typing import Dict, List

logger = logging.getLogger("tatarsky_nerv")

_NLP = None
_BACKEND = None


def _try_load_spacy():
    global _NLP, _BACKEND
    try:
        import spacy  # type: ignore
        _NLP = spacy.load("ru_core_news_lg")
        _BACKEND = "spacy"
        logger.info("NER: используется spaCy ru_core_news_lg")
    except Exception as exc:  # noqa: BLE001
        logger.warning(
            "spaCy/ru_core_news_lg недоступны (%s). Использую regex-fallback NER. "
            "Для полноценного NER: pip install spacy && "
            "python -m spacy download ru_core_news_lg", exc
        )
        _BACKEND = "regex-fallback"


def _ensure_backend():
    if _BACKEND is None:
        _try_load_spacy()


_NUMBER_RE = re.compile(
    r"(?<![A-Za-zРр\-])(\d[\d\s]*[.,]?\d*)\s*(млн|млрд|тыс\.?|га|человек|чел\.|руб\.|км|%)?",
    re.IGNORECASE,
)
_CAPITALIZED_RE = re.compile(r"\b[А-ЯЁ][а-яё]+(?:-[А-ЯЁа-яё]+)?\b")
# Номера трасс / артикулы — не «ключевые цифры» для заголовка
_NOISE_NUMBER_RE = re.compile(r"^(?:254|51|52|53|54)$")


def _meaningful_numbers(text: str) -> List[str]:
    found = []
    for m in _NUMBER_RE.finditer(text):
        num, unit = m.group(1), (m.group(2) or "").strip()
        compact = num.replace(" ", "")
        if _NOISE_NUMBER_RE.match(compact) and not unit:
            continue
        # голые мелкие числа без единицы часто мусор
        try:
            val = float(compact.replace(",", "."))
        except ValueError:
            continue
        if unit:
            found.append(f"{compact} {unit}".strip())
        elif val >= 10:
            found.append(compact)
    return list(dict.fromkeys(found))


def extract_entities(text: str) -> Dict[str, List[str]]:
    """Возвращает словарь {"locations": [...], "persons": [...], "numbers": [...]}"""
    _ensure_backend()
    numbers = _meaningful_numbers(text)

    if _BACKEND == "spacy" and _NLP is not None:
        doc = _NLP(text)
        locations, persons, orgs = [], [], []
        for ent in doc.ents:
            if ent.label_ in ("LOC", "GPE"):
                locations.append(ent.text)
            elif ent.label_ == "PER":
                persons.append(ent.text)
            elif ent.label_ == "ORG":
                orgs.append(ent.text)
        return {
            "locations": list(dict.fromkeys(locations)),
            "persons": list(dict.fromkeys(persons)),
            "organizations": list(dict.fromkeys(orgs)),
            "numbers": numbers,
        }

    candidates = _CAPITALIZED_RE.findall(text)
    return {
        "locations": [],
        "persons": [],
        "organizations": [],
        "candidates": list(dict.fromkeys(candidates)),
        "numbers": numbers,
    }


def all_entity_strings(text: str) -> List[str]:
    """Сущности для контроля саммари: персоны/орги/локации, без шумных candidates."""
    ents = extract_entities(text)
    flat: List[str] = []
    for key in ("locations", "persons", "organizations"):
        flat.extend(ents.get(key, []))
    return flat
