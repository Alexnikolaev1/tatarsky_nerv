"""
filters/editorial.py
Редакционные ворота + kill-list + причины карантина + trust из решений редактора.
"""
from __future__ import annotations

import logging
from typing import List, Optional, Tuple

logger = logging.getLogger("tatarsky_nerv")


def _set_reason(item, reason: str) -> None:
    item.quarantined = True
    prev = getattr(item, "quarantine_reason", None) or ""
    item.quarantine_reason = f"{prev}; {reason}".strip("; ") if prev else reason


def apply_editorial_gates(
    items: List,
    pipeline_cfg: dict,
    db=None,
    kill_sources: Optional[List[str]] = None,
    kill_urls: Optional[List[str]] = None,
) -> Tuple[List, dict]:
    allow_synthetic = pipeline_cfg.get("allow_synthetic", False)
    quarantine_review = pipeline_cfg.get("quarantine_needs_review", True)
    max_unverified = int(pipeline_cfg.get("max_unverified_in_issue", 3))
    require_min_official = int(pipeline_cfg.get("require_min_official", 0))

    kill_sources = {s.lower() for s in (kill_sources or [])}
    kill_urls = set(kill_urls or [])

    dropped_synthetic = 0
    dropped_kill = 0
    kept: List = []

    for item in items:
        if getattr(item, "is_synthetic", False) and not allow_synthetic:
            dropped_synthetic += 1
            continue

        reason = None
        if db is not None:
            reason = db.is_killed(
                url=item.url or "",
                source_name=item.source_name or "",
                fingerprint=item.fingerprint(),
            )
        if not reason and item.source_name.lower() in kill_sources:
            reason = "kill-list:source"
        if not reason and item.url in kill_urls:
            reason = "kill-list:url"
        if reason:
            dropped_kill += 1
            logger.info("Kill-list: '%s' (%s)", item.title[:50], reason)
            continue

        # ранее редактор hold/reject по URL?
        item.editorial_decision = None
        kept.append(item)

    official_count = sum(
        1 for i in kept
        if i.source_type in ("official", "html") and not getattr(i, "is_synthetic", False)
    )

    quarantined = 0
    if quarantine_review:
        for item in kept:
            status = getattr(item, "verification_status", "")
            if item.source_type in ("telegram", "vk") or item.is_synthetic:
                if item.needs_review or status in (
                    "unverified", "related_official", "synthetic",
                ):
                    if status == "related_official":
                        _set_reason(
                            item,
                            "есть смежное офиц. сообщение, но нет полного подтверждения",
                        )
                    elif status == "synthetic":
                        _set_reason(item, "синтетические/демо-данные")
                    else:
                        _set_reason(item, "нет официального подтверждения")
                    quarantined += 1

    open_unverified = [
        i for i in kept
        if not i.quarantined and i.needs_review and i.source_type in ("telegram", "vk")
    ]
    overflow = 0
    if len(open_unverified) > max_unverified:
        open_unverified.sort(key=lambda i: (i.geo_score, i.priority))
        for item in (open_unverified[:-max_unverified] if max_unverified > 0 else open_unverified):
            _set_reason(item, "превышен лимит непроверенных в выпуске")
            overflow += 1

    # trust bonus/penalty уже в ranking; здесь только отчёт
    trust_map = db.source_trust_map() if db is not None else {}

    health = {
        "dropped_synthetic": dropped_synthetic,
        "dropped_kill": dropped_kill,
        "quarantined": quarantined + overflow,
        "official_count": official_count,
        "require_min_official": require_min_official,
        "official_gate_ok": official_count >= require_min_official,
        "allow_synthetic": allow_synthetic,
        "learned_sources": len(trust_map),
    }

    if dropped_synthetic or dropped_kill:
        logger.info(
            "Редполитика: synthetic−%d, kill−%d", dropped_synthetic, dropped_kill
        )
    if quarantined or overflow:
        logger.info(
            "Редполитика: в карантине %d (needs_review/лимит)",
            quarantined + overflow,
        )

    return kept, health
