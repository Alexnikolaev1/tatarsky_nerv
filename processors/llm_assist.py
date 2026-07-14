"""
processors/llm_assist.py
Интеллект карантина: заголовок / лид / «почему на проверку» / разбор спора цифр.

Без API — сильный эвристический fallback (не пустой).
С API — OpenAI-совместимый chat + жёсткий фактчек.
"""
from __future__ import annotations

import logging
import os
import re
from typing import List, Optional

logger = logging.getLogger("tatarsky_nerv")


def _api_enabled(cfg: dict) -> bool:
    llm = cfg.get("llm") or {}
    if not llm.get("enabled"):
        return False
    key_env = llm.get("api_key_env", "OPENAI_API_KEY")
    return bool(os.environ.get(key_env) or llm.get("api_key"))


def _client(cfg: dict):
    llm = cfg.get("llm") or {}
    key = os.environ.get(llm.get("api_key_env", "OPENAI_API_KEY")) or llm.get("api_key")
    base = llm.get("base_url", "https://api.openai.com/v1")
    import requests

    def chat(messages, max_tokens=220) -> Optional[str]:
        try:
            resp = requests.post(
                f"{base.rstrip('/')}/chat/completions",
                headers={
                    "Authorization": f"Bearer {key}",
                    "Content-Type": "application/json",
                },
                json={
                    "model": llm.get("model", "gpt-4o-mini"),
                    "messages": messages,
                    "temperature": 0.15,
                    "max_tokens": max_tokens,
                },
                timeout=35,
            )
            resp.raise_for_status()
            return resp.json()["choices"][0]["message"]["content"].strip()
        except Exception as exc:  # noqa: BLE001
            logger.warning("LLM вызов сбой: %s", exc)
            return None

    return chat


def _fact_safe(original: str, generated: str, must_keep: List[str]) -> bool:
    if not generated or len(generated) < 8:
        return False
    orig_nums = set(re.findall(r"\d+(?:[.,]\d+)?", original))
    gen_nums = set(re.findall(r"\d+(?:[.,]\d+)?", generated))
    invented = gen_nums - orig_nums
    if any(len(n.replace(".", "").replace(",", "")) >= 2 for n in invented):
        return False
    missing = [e for e in must_keep if e and len(e) >= 4 and e.lower() not in generated.lower()]
    return len(missing) <= 1


def _heuristic_review_reason(item) -> str:
    status = getattr(item, "verification_status", "") or ""
    q = getattr(item, "quarantine_reason", None) or ""
    if q:
        return q
    if status == "related_official":
        related = getattr(item, "related_official_title", "") or "официальное сообщение"
        return f"Есть смежное: «{related[:60]}», но нет полного совпадения фактов/дат"
    if status == "synthetic":
        return "Синтетические данные — только для отладки пайплайна"
    if getattr(item, "fact_ledger", None) and item.fact_ledger.get("disputes"):
        return item.fact_ledger["disputes"][0]
    if item.source_type in ("telegram", "vk") and not item.verified:
        locs = ", ".join((item.matched_toponyms or [])[:2]) or "локация есть"
        return f"Соцсеть без официального подтверждения ({locs})"
    return "Требуется проверка редактором"


def _heuristic_dispute_brief(item) -> Optional[str]:
    ledger = getattr(item, "fact_ledger", None) or {}
    disputes = ledger.get("disputes") or []
    if not disputes:
        return None
    claims = ledger.get("claims") or {}
    lines = ["Спор версий:"]
    for d in disputes[:2]:
        lines.append(f"• {d}")
    # показать provenance по первому спорному unit
    for unit, clist in claims.items():
        if len({round(c["value"], 2) for c in clist}) >= 2:
            for c in clist[:4]:
                lines.append(
                    f"  — {c['source_name']}: {c['value']:g} {unit} "
                    f"(«{c.get('snippet','')[:50]}»)"
                )
            break
    return "\n".join(lines)


def enrich_with_llm(items: List, config: dict) -> List:
    """Обогащает карантинные и топ-материалы. Без LLM — эвристики."""
    llm_cfg = config.get("llm") or {}
    use_api = _api_enabled(config)
    chat = _client(config) if use_api else None
    max_items = int(llm_cfg.get("max_items", 16))

    # приоритет: quarantine first
    ordered = sorted(
        items,
        key=lambda i: (not i.quarantined, not i.needs_review, -i.priority),
    )

    processed = 0
    for item in ordered:
        item.review_reason = item.review_reason or _heuristic_review_reason(item)
        brief = _heuristic_dispute_brief(item)
        if brief:
            item.dispute_brief = brief

        if not use_api or chat is None:
            continue
        if processed >= max_items:
            continue
        # LLM только для карантина / review или rewrite флагов
        focus = item.quarantined or item.needs_review or llm_cfg.get("rewrite_all")
        if not focus and not llm_cfg.get("rewrite_headline"):
            continue

        must = list(item.matched_toponyms or [])[:3] + list(item.numbers_found or [])[:2]
        blob = (item.text or "")[:1400]
        processed += 1

        if llm_cfg.get("rewrite_headline", True):
            out = chat([{
                "role": "user",
                "content": (
                    "Редактор районной газеты (Новосибирская область). "
                    "Один заголовок ≤90 символов, без выдуманных фактов.\n\n"
                    f"{blob}\n\nЗаголовок:"
                ),
            }], max_tokens=80)
            if out and _fact_safe(blob, out, must):
                item.generated_headline = out.split("\n")[0].strip().strip('"«»')

        if llm_cfg.get("rewrite_lead", True):
            out = chat([{
                "role": "user",
                "content": (
                    "Лид 1–2 предложения. Сохрани цифры и топонимы. Без выдумок.\n\n"
                    f"{blob}\n\nЛид:"
                ),
            }], max_tokens=140)
            if out and _fact_safe(blob, out, must):
                item.summary = out.strip()

        if item.quarantined or item.needs_review:
            dispute = getattr(item, "dispute_brief", "") or ""
            out = chat([{
                "role": "system",
                "content": "Ты строгий редактор фактчека районной газеты. Отвечай по-русски коротко.",
            }, {
                "role": "user",
                "content": (
                    "Одной-двумя фразами: почему нельзя публиковать без проверки. "
                    "Если есть спор цифр — укажи, кому верить осторожнее (соцсеть vs официальный).\n"
                    f"Статус: {item.verification_status}\n"
                    f"Системная причина: {item.quarantine_reason or item.review_reason}\n"
                    f"Спор:\n{dispute}\n"
                    f"Текст:\n{blob[:600]}"
                ),
            }], max_tokens=160)
            if out:
                item.review_reason = out.split("\n")[0].strip()
                if len(out) > 40:
                    item.dispute_brief = out

    return items
