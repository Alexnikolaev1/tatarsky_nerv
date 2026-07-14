"""
publisher/audio_builder.py
Аудио-дайджест: озвучка заголовков и лид-абзацев через edge-tts (ТЗ п.4.3).

edge-tts требует сетевого доступа к сервису Microsoft Edge TTS и
установленного пакета `edge-tts`. Если недоступен — модуль пропускает
генерацию аудио и логирует предупреждение (не ломает остальной пайплайн).

Длительность дайджеста ограничивается на уровне отбора новостей
(top N по приоритету), а не обрезкой готового аудио, чтобы не рвать
предложения на середине.
"""
from __future__ import annotations

import asyncio
import logging
import os
from typing import List

logger = logging.getLogger("tatarsky_nerv")

VOICE = "ru-RU-DmitryNeural"
MAX_ITEMS_FOR_AUDIO = 6  # эмпирический лимит, чтобы уложиться в ~2 минуты


def _build_script(items: List) -> str:
    top_items = sorted(items, key=lambda i: i.priority, reverse=True)[:MAX_ITEMS_FOR_AUDIO]
    parts = ["Татарский нерв. Аудио-дайджест новостей."]
    for item in top_items:
        headline = item.generated_headline or item.title
        lead = item.summary or ""
        parts.append(f"{headline}. {lead}")
    return " ".join(parts)


async def _synthesize(text: str, output_path: str):
    import edge_tts  # type: ignore

    communicate = edge_tts.Communicate(text, VOICE)
    await communicate.save(output_path)


def build_audio_digest(items: List, output_dir: str, issue_date) -> str | None:
    os.makedirs(output_dir, exist_ok=True)
    filename = f"digest_{issue_date.strftime('%Y-%m-%d')}.mp3"
    output_path = os.path.join(output_dir, filename)

    script_text = _build_script(items)
    if not script_text.strip():
        logger.info("Аудио-дайджест: нет новостей для озвучки, пропуск.")
        return None

    try:
        import edge_tts  # noqa: F401  (проверка наличия пакета)
    except ImportError:
        logger.warning(
            "edge-tts не установлен (pip install edge-tts) — аудио-дайджест пропущен."
        )
        return None

    try:
        asyncio.run(_synthesize(script_text, output_path))
        logger.info("Аудио-дайджест сохранён: %s", output_path)
        return output_path
    except Exception as exc:  # noqa: BLE001
        logger.error("Ошибка генерации аудио-дайджеста: %s", exc)
        return None
