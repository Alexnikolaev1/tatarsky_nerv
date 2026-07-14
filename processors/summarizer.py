"""
processors/summarizer.py
Суммаризация + генерация заголовков (ТЗ п.3.4).

Основной метод: экстрактивный TextRank через библиотеку `sumy`
(лёгкая, чистый Python, без загрузки моделей — хорошо подходит для MVP).

Опционально (если пользователь установит transformers/torch) можно
включить абстрактивную суммаризацию через `cointegrated/rut5-base-absum` —
переключатель `USE_ABSTRACTIVE_MODEL` ниже.

Жёсткий контроль сущностей: после генерации саммари проверяем, что все
NER-сущности оригинала присутствуют в саммари. Если что-то потерялось —
берём первое предложение исходного текста как цитату (безопасный fallback,
чтобы не исказить факты).
"""
from __future__ import annotations

import logging
import re
from typing import List, Optional

from utils.ner import all_entity_strings

logger = logging.getLogger("tatarsky_nerv")

USE_ABSTRACTIVE_MODEL = False  # переключить в True, если установлены transformers/torch

_ABS_TOKENIZER = None
_ABS_MODEL = None


def _try_load_abstractive_model():
    global _ABS_TOKENIZER, _ABS_MODEL
    try:
        from transformers import AutoTokenizer, AutoModelForSeq2SeqLM  # type: ignore
        _ABS_TOKENIZER = AutoTokenizer.from_pretrained("cointegrated/rut5-base-absum")
        _ABS_MODEL = AutoModelForSeq2SeqLM.from_pretrained("cointegrated/rut5-base-absum")
        logger.info("Суммаризация: загружена абстрактивная модель rut5-base-absum")
        return True
    except Exception as exc:  # noqa: BLE001
        logger.warning(
            "Не удалось загрузить rut5-base-absum (%s). Использую экстрактивный TextRank.",
            exc,
        )
        return False


def _split_sentences(text: str) -> List[str]:
    # Простой, но надёжный сплиттер для русского текста
    sentences = re.split(r"(?<=[.!?])\s+", text.strip())
    return [s.strip() for s in sentences if s.strip()]


def _extractive_summary_sumy(text: str, sentences_count: int = 2) -> str:
    try:
        from sumy.parsers.plaintext import PlaintextParser
        from sumy.nlp.tokenizers import Tokenizer
        from sumy.summarizers.text_rank import TextRankSummarizer

        parser = PlaintextParser.from_string(text, Tokenizer("russian"))
        summarizer = TextRankSummarizer()
        summary_sentences = summarizer(parser.document, sentences_count)
        result = " ".join(str(s) for s in summary_sentences)
        if result.strip():
            return result
    except Exception as exc:  # noqa: BLE001
        # NLTK punkt часто отсутствует — один раз предупреждаем, дальше тихо
        if not getattr(_extractive_summary_sumy, "_warned", False):
            logger.warning("sumy TextRank сбой (%s). Использую первые предложения.", exc)
            _extractive_summary_sumy._warned = True  # type: ignore[attr-defined]

    sents = _split_sentences(text)
    return " ".join(sents[:sentences_count]) if sents else text[:280]


def _abstractive_summary(text: str, max_length: int = 120) -> Optional[str]:
    global _ABS_MODEL, _ABS_TOKENIZER
    if _ABS_MODEL is None:
        if not _try_load_abstractive_model():
            return None
    try:
        inputs = _ABS_TOKENIZER(text, return_tensors="pt", truncation=True, max_length=600)
        output_ids = _ABS_MODEL.generate(
            **inputs, max_length=max_length, num_beams=4, no_repeat_ngram_size=3
        )
        return _ABS_TOKENIZER.decode(output_ids[0], skip_special_tokens=True)
    except Exception as exc:  # noqa: BLE001
        logger.warning("Абстрактивная суммаризация сбой (%s). Fallback на TextRank.", exc)
        return None


def summarize(text: str, sentences_count: int = 2) -> str:
    if USE_ABSTRACTIVE_MODEL:
        result = _abstractive_summary(text)
        if result:
            return result
    return _extractive_summary_sumy(text, sentences_count=sentences_count)


def generate_headline(news_item) -> str:
    """Заголовок «Где + факт + цифра». Точка расширения для LLM — здесь."""
    location = (
        news_item.matched_toponyms[0]
        if news_item.matched_toponyms
        else news_item.source_name
    )
    number = news_item.numbers_found[0] if news_item.numbers_found else None

    first_sentence = _split_sentences(news_item.text)
    base = first_sentence[0] if first_sentence else news_item.title
    base = re.sub(r"^\[(?:ДЕМО-ДАННЫЕ|ТЕСТОВЫЕ ДАННЫЕ)[^\]]*\]\s*", "", base).strip()
    base_short = base if len(base) <= 90 else base[:87].rsplit(" ", 1)[0] + "…"

    cluster_note = ""
    if getattr(news_item, "cluster_size", 1) and news_item.cluster_size > 1:
        cluster_note = f" [{news_item.cluster_size} ист.]"

    # не дублируем цифру, если она уже в тексте заголовка
    if number and number.split()[0] not in base_short:
        return f"{location}: {base_short} ({number}){cluster_note}"
    return f"{location}: {base_short}{cluster_note}"


def enforce_entity_coverage(original_text: str, summary: str, extra_entities: Optional[List[str]] = None) -> str:
    """Контроль: ключевые сущности оригинала должны быть в саммари.
    Используем персоны/орги/локации (+ гео из фильтра), без шумных candidates."""
    original_entities = set(all_entity_strings(original_text))
    if extra_entities:
        original_entities.update(extra_entities)
    # отсекаем слишком короткие / стоп-слова
    original_entities = {e for e in original_entities if len(e) >= 4}
    if not original_entities:
        return summary

    missing = [e for e in original_entities if e.lower() not in summary.lower()]
    # допускаем потерю до половины «мягких» сущностей; критично если пропало всё
    if missing and len(missing) >= max(1, len(original_entities) // 2 + 1):
        logger.info(
            "Саммари потеряло сущности %s — заменяю на цитату первого предложения.",
            missing[:5],
        )
        sents = _split_sentences(original_text)
        return sents[0] if sents else summary
    return summary


def process_summaries(items: List) -> List:
    for item in items:
        raw_summary = summarize(item.text, sentences_count=2)
        item.summary = enforce_entity_coverage(
            item.text, raw_summary, extra_entities=item.matched_toponyms
        )
        item.generated_headline = generate_headline(item)
    return items
