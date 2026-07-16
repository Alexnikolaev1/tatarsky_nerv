"""
filters/geo.py
Геофильтр с иерархией весов топонимов (ТЗ п.3.2).

Логика:
  - Загружаем config/geo_weights.yaml.
  - Ищем каждый топоним в тексте (регистронезависимо, по границам слов).
  - Суммируем веса. Для Новосибирска-города применяем exception_weight,
    если рядом встречается один из exception_triggers.
  - Для приграничных омских районов вес начисляется, только если найден
    конкретный населённый пункт из списка.
  - Если итоговый score <= drop_if_score_leq -> новость отбрасывается.
"""
from __future__ import annotations

import logging
import re
from typing import Dict, List, Tuple

import yaml

logger = logging.getLogger("tatarsky_nerv")


def load_geo_weights(path: str = "config/geo_weights.yaml") -> Dict:
    with open(path, "r", encoding="utf-8") as f:
        return yaml.safe_load(f)


def _find_toponym(text: str, toponym: str) -> bool:
    """Ищем топоним с учётом падежей, без ложных срабатываний на «Татарстан»
    и без засчитывания «Татарский район» только по слову «Татарске»."""
    flags = re.IGNORECASE
    if re.search(r"\b" + re.escape(toponym), text, flags=flags):
        return True

    parts = toponym.split()
    if len(parts) == 1:
        # однословный: стем, но не короче 5 символов (защита от «Татар» → «Татарстан»)
        if len(toponym) > 5:
            stem = toponym[:-1]
            if len(stem) >= 5 and re.search(r"\b" + re.escape(stem), text, flags=flags):
                # отсекаем явно чужие: Татарстан vs Татарск
                if toponym.lower().startswith("татарск") and re.search(
                    r"\bтатарстан", text, flags=flags
                ):
                    if not re.search(r"\bтатарск", text, flags=flags):
                        return False
                return True
        return False

    # многословный: нужна связка «голова + хвост» (с падежами)
    head, tail = parts[0], parts[-1]
    head_stem = head[:-2] if len(head) > 6 else head
    tail_stem = tail[:-2] if len(tail) > 4 else tail
    pattern = (
        rf"\b{re.escape(head_stem)}\w{{0,5}}\s+"
        rf"{re.escape(tail_stem)}\w{{0,5}}"
    )
    return re.search(pattern, text, flags=flags) is not None


def compute_geo_score(text: str, geo_weights: Dict) -> Tuple[float, List[str]]:
    """Возвращает (итоговый_score, [список найденных топонимов])."""
    score = 0.0
    matched: List[str] = []

    # Сначала положительные группы — чтобы «Новосибирская область» отменяла
    # штраф города (иначе -100 + 1.2 = дроп всех областных сводок МЧС/МВД).
    city_group = None
    city_found: List[str] = []
    positive_hits = False

    for group_key, group in geo_weights.items():
        toponyms = group.get("toponyms", [])
        found_in_group = [t for t in toponyms if _find_toponym(text, t)]
        if not found_in_group:
            continue

        if group_key == "novosibirsk_city":
            city_group = group
            city_found = found_in_group
            continue

        if group.get("require_specific_toponym"):
            score += group.get("weight", 0) * len(found_in_group)
            matched.extend(found_in_group)
            positive_hits = True
            continue

        score += group.get("weight", 0) * len(found_in_group)
        matched.extend(found_in_group)
        if group.get("weight", 0) > 0:
            positive_hits = True

    if city_group and city_found:
        triggers = city_group.get("exception_triggers", [])
        has_exception = any(_find_toponym(text, trig) for trig in triggers)
        # Областная/окружная новость, где мелькает город — не штрафуем
        if positive_hits or has_exception:
            weight = city_group.get("exception_weight", 0.5)
        else:
            weight = city_group.get("weight", -100)
        score += weight * len(city_found)
        matched.extend(city_found)

    return score, matched


def apply_geo_filter(
    items: List,
    geo_weights: Dict,
    drop_if_score_leq: float = 0,
    keep_official_oblast: bool = True,
) -> List:
    survivors = []
    for item in items:
        full_text = f"{item.title}\n{item.text}"
        score, matched = compute_geo_score(full_text, geo_weights)
        item.geo_score = score
        item.matched_toponyms = matched

        if score <= drop_if_score_leq:
            # Официальные сводки НСО без явного топонима округа — в карантин, не в мусор
            if (
                keep_official_oblast
                and getattr(item, "source_type", "") == "official"
                and score > -50
            ):
                item.needs_review = True
                item.review_reason = (item.review_reason or "") + " | geo:weak_toponym"
                survivors.append(item)
                continue
            logger.info(
                "Отброшено гео-фильтром (score=%.2f): '%s'", score, item.title[:60]
            )
            continue
        survivors.append(item)
    return survivors
