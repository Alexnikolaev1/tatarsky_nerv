"""
publisher/board_state.py
Сериализация состояния выпуска для живой доски (JSON snapshot).
"""
from __future__ import annotations

import json
import logging
import os
from datetime import datetime
from typing import Any, Dict, List, Optional

logger = logging.getLogger("tatarsky_nerv")


def dump_board_state(
    items: List,
    events: List,
    output_dir: str,
    newspaper_name: str,
    run_date: datetime,
    health: Optional[dict] = None,
    silent_sources: Optional[list] = None,
    audit: Optional[list] = None,
    source_health: Optional[dict] = None,
    diagnostics: Optional[dict] = None,
) -> str:
    os.makedirs(output_dir, exist_ok=True)

    def item_payload(i) -> dict:
        return {
            "id": i.id,
            "title": i.title,
            "headline": i.generated_headline or i.title,
            "summary": i.summary or (i.text or "")[:320],
            "url": i.url,
            "source_name": i.source_name,
            "source_type": i.source_type,
            "category": i.category,
            "priority": i.priority,
            "quality_score": i.quality_score,
            "verified": bool(i.verified),
            "verification_status": getattr(i, "verification_status", ""),
            "needs_review": bool(i.needs_review),
            "quarantined": bool(i.quarantined),
            "quarantine_reason": getattr(i, "quarantine_reason", None),
            "review_reason": getattr(i, "review_reason", None),
            "dispute_brief": getattr(i, "dispute_brief", None),
            "fact_ledger": getattr(i, "fact_ledger", None) or {},
            "is_official_bulletin": bool(i.is_official_bulletin),
            "is_synthetic": bool(i.is_synthetic),
            "cluster_size": i.cluster_size,
            "cluster_sources": i.cluster_sources,
            "published_at": i.published_at.isoformat() if i.published_at else None,
            "editorial_decision": getattr(i, "editorial_decision", None),
        }

    sh = source_health or {}
    ok_n = sum(1 for h in sh.values() if (h or {}).get("status") == "ok")
    err_n = sum(1 for h in sh.values() if (h or {}).get("status") == "error")
    empty_n = sum(1 for h in sh.values() if (h or {}).get("status") == "empty")

    state: Dict[str, Any] = {
        "newspaper_name": newspaper_name,
        "run_date": run_date.isoformat(),
        "generated_at": datetime.utcnow().isoformat() + "Z",
        "health": health or {},
        "silent_sources": silent_sources or [],
        "audit": audit or [],
        "source_health": sh,
        "diagnostics": diagnostics or {
            "items": len(items),
            "sources_ok": ok_n,
            "sources_error": err_n,
            "sources_empty": empty_n,
        },
        "items": [item_payload(i) for i in items],
        "events": [
            e.to_dict() if hasattr(e, "to_dict") else e for e in (events or [])
        ],
    }

    path = os.path.join(output_dir, "board_state_latest.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)
    stamped = os.path.join(
        output_dir, f"board_state_{run_date.strftime('%Y-%m-%d_%H%M')}.json"
    )
    with open(stamped, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)
    logger.info("Состояние доски: %s (%d items)", path, len(items))
    return path


def load_board_state(output_dir: str) -> Optional[dict]:
    path = os.path.join(output_dir, "board_state_latest.json")
    if not os.path.isfile(path):
        return None
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)
