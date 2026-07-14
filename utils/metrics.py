"""
utils/metrics.py
Метрики качества прогона и недельный срез.
"""
from __future__ import annotations

import json
import logging
import os
from datetime import datetime
from typing import Any, Dict, List, Optional

logger = logging.getLogger("tatarsky_nerv")


def compute_run_metrics(
    items: List,
    stats: List,
    events: List,
    health: dict,
    silent_sources: Optional[list] = None,
) -> Dict[str, Any]:
    total = len(items)
    quarantined = sum(1 for i in items if i.quarantined)
    verified = sum(1 for i in items if i.verified)
    conflicts = 0
    for ev in events:
        d = ev.to_dict() if hasattr(ev, "to_dict") else ev
        conflicts += len(d.get("conflicts") or [])

    by_status = {}
    for i in items:
        st = getattr(i, "verification_status", "unknown") or "unknown"
        by_status[st] = by_status.get(st, 0) + 1

    return {
        "total": total,
        "quarantined": quarantined,
        "verified": verified,
        "verified_ratio": round(verified / total, 3) if total else 0.0,
        "quarantine_ratio": round(quarantined / total, 3) if total else 0.0,
        "conflicts": conflicts,
        "by_status": by_status,
        "editorial_health": health,
        "silent_sources": len(silent_sources or []),
        "stages": [s.to_dict() if hasattr(s, "to_dict") else s for s in stats],
    }


def write_metrics(
    metrics: dict,
    output_dir: str,
    run_date: datetime,
    db=None,
) -> str:
    os.makedirs(output_dir, exist_ok=True)
    path = os.path.join(output_dir, f"metrics_{run_date.strftime('%Y-%m-%d')}.json")
    # накопительный файл за день
    existing = []
    if os.path.isfile(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                existing = json.load(f)
                if not isinstance(existing, list):
                    existing = [existing]
        except Exception:  # noqa: BLE001
            existing = []
    metrics = {**metrics, "recorded_at": datetime.utcnow().isoformat() + "Z"}
    existing.append(metrics)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(existing, f, ensure_ascii=False, indent=2)

    if db is not None:
        try:
            db.save_run_metrics(run_date.date().isoformat(), metrics)
        except Exception as exc:  # noqa: BLE001
            logger.debug("metrics DB: %s", exc)

    weekly_path = os.path.join(output_dir, "metrics_weekly.json")
    if db is not None:
        try:
            weekly = summarize_weekly(db.weekly_metrics(7))
            with open(weekly_path, "w", encoding="utf-8") as f:
                json.dump(weekly, f, ensure_ascii=False, indent=2)
        except Exception as exc:  # noqa: BLE001
            logger.debug("weekly metrics: %s", exc)

    logger.info("Метрики: %s", path)
    return path


def summarize_weekly(runs: List[dict]) -> dict:
    if not runs:
        return {"runs": 0, "message": "нет прогонов за 7 дней"}
    n = len(runs)
    avg = lambda key: round(sum(r.get(key, 0) or 0 for r in runs) / n, 3)
    return {
        "runs": n,
        "avg_total": avg("total"),
        "avg_verified_ratio": avg("verified_ratio"),
        "avg_quarantine_ratio": avg("quarantine_ratio"),
        "total_conflicts": sum(r.get("conflicts", 0) or 0 for r in runs),
        "total_silent_alerts": sum(r.get("silent_sources", 0) or 0 for r in runs),
        "period_days": 7,
    }
