"""
publisher/report.py
JSON-отчёт прогона для редакции: статистика стадий, топ новостей,
флаги needs_review, доля негатива, источники.
"""
from __future__ import annotations

import json
import logging
import os
from datetime import datetime
from typing import Any, Dict, List, Optional

logger = logging.getLogger("tatarsky_nerv")


def build_run_report(
    items: List,
    stats: List,
    artifacts: Dict[str, Any],
    run_date: datetime,
    output_dir: str,
    negativity_ratio: float = 0.0,
) -> str:
    os.makedirs(output_dir, exist_ok=True)
    by_category: Dict[str, int] = {}
    by_source: Dict[str, int] = {}
    needs_review = []
    top = []

    for item in items:
        cat = item.category or "Прочее"
        by_category[cat] = by_category.get(cat, 0) + 1
        by_source[item.source_name] = by_source.get(item.source_name, 0) + 1
        if item.needs_review or item.quarantined:
            needs_review.append({
                "id": item.id,
                "title": item.generated_headline or item.title,
                "source": item.source_name,
                "url": item.url,
                "reason": getattr(item, "review_reason", None)
                or getattr(item, "quarantine_reason", None),
                "quarantined": bool(item.quarantined),
            })
        top.append({
            "id": item.id,
            "headline": item.generated_headline or item.title,
            "category": item.category,
            "priority": item.priority,
            "quality_score": item.quality_score,
            "geo_score": item.geo_score,
            "sentiment": item.sentiment,
            "verified": item.verified,
            "verification_status": getattr(item, "verification_status", None),
            "needs_review": item.needs_review,
            "quarantined": bool(item.quarantined),
            "quarantine_reason": getattr(item, "quarantine_reason", None),
            "cluster_size": item.cluster_size,
            "cluster_sources": item.cluster_sources,
            "source": item.source_name,
            "url": item.url,
        })

    top.sort(key=lambda x: x["quality_score"], reverse=True)

    events = artifacts.get("events") or []
    events_payload = [
        e.to_dict() if hasattr(e, "to_dict") else e for e in events
    ]

    report = {
        "generated_at": datetime.utcnow().isoformat() + "Z",
        "run_date": run_date.date().isoformat(),
        "summary": {
            "total_in_issue": len(items),
            "needs_review_count": len(needs_review),
            "quarantined_count": sum(1 for i in items if getattr(i, "quarantined", False)),
            "synthetic_count": sum(1 for i in items if getattr(i, "is_synthetic", False)),
            "events_count": len(events_payload),
            "conflicts_count": sum(len(e.get("conflicts") or []) for e in events_payload),
            "negativity_ratio": round(negativity_ratio, 3),
            "categories": by_category,
            "sources": by_source,
        },
        "editorial_health": artifacts.get("editorial_health", {}),
        "source_health": artifacts.get("source_health", {}),
        "silent_sources": artifacts.get("silent_sources", []),
        "events": events_payload,
        "stages": [s.to_dict() if hasattr(s, "to_dict") else s for s in stats],
        "artifacts": {
            k: v for k, v in artifacts.items()
            if k.endswith("_path") or k.endswith("_paths") or k in ("docx_path",)
        },
        "needs_review": needs_review,
        "top_stories": top[:15],
    }

    filename = f"run_report_{run_date.strftime('%Y-%m-%d_%H%M')}.json"
    path = os.path.join(output_dir, filename)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    logger.info("Отчёт прогона сохранён: %s", path)
    return path
