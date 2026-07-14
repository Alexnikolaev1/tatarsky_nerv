"""
publisher/infographics.py
Простая инфографика для новостей с числовыми данными (ТЗ п.4.2, опционально).
Строит простую столбчатую диаграмму через Matplotlib, если в новости
удалось извлечь 2+ сопоставимых числа (упрощённая эвристика для MVP).
"""
from __future__ import annotations

import logging
import os
import re
from typing import List, Optional

import matplotlib
matplotlib.use("Agg")  # без GUI-бэкенда, для серверного окружения
import matplotlib.pyplot as plt

logger = logging.getLogger("tatarsky_nerv")

_NUM_RE = re.compile(r"\d+(?:[.,]\d+)?")


def _clean_number(raw: str) -> Optional[float]:
    try:
        return float(raw.replace(",", ".").replace(" ", ""))
    except ValueError:
        return None


def maybe_build_chart(item, output_dir: str) -> Optional[str]:
    """Если у новости есть 2+ числа — строит простую диаграмму сравнения.
    Возвращает путь к PNG или None, если диаграмма не имеет смысла."""
    numbers = []
    for raw in item.numbers_found:
        val = _clean_number(_NUM_RE.search(raw).group()) if _NUM_RE.search(raw) else None
        if val is not None:
            numbers.append(val)

    if len(numbers) < 2:
        return None

    os.makedirs(output_dir, exist_ok=True)
    fig, ax = plt.subplots(figsize=(4, 3))
    labels = [f"№{i+1}" for i in range(len(numbers))]
    ax.bar(labels, numbers, color="#b03030")
    ax.set_title(item.category or "Данные", fontsize=10)
    fig.tight_layout()

    path = os.path.join(output_dir, f"chart_{item.id}.png")
    fig.savefig(path, dpi=110)
    plt.close(fig)
    return path


def build_all_charts(items: List, output_dir: str) -> List[str]:
    paths = []
    for item in items:
        try:
            path = maybe_build_chart(item, output_dir)
            if path:
                paths.append(path)
        except Exception as exc:  # noqa: BLE001
            logger.warning("Ошибка построения инфографики для '%s': %s", item.title[:50], exc)
    return paths
