"""
core/events.py
Карточка события + цифровой след (provenance) + споры версий.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Dict, List, Optional

from core.provenance import FactLedger, build_fact_ledger


@dataclass
class EventConflict:
    kind: str
    detail: str


@dataclass
class EventCard:
    event_id: str
    headline: str
    category: Optional[str]
    primary_source: str
    primary_url: str
    confirmed: bool
    needs_review: bool
    quarantined: bool
    timeline: List[Dict[str, Any]] = field(default_factory=list)
    sources: List[str] = field(default_factory=list)
    conflicts: List[EventConflict] = field(default_factory=list)
    numbers: List[str] = field(default_factory=list)
    toponyms: List[str] = field(default_factory=list)
    leader_id: str = ""
    summary: str = ""
    fact_ledger: Optional[Dict[str, Any]] = None

    def to_dict(self) -> dict:
        return {
            "event_id": self.event_id,
            "headline": self.headline,
            "category": self.category,
            "primary_source": self.primary_source,
            "primary_url": self.primary_url,
            "confirmed": self.confirmed,
            "needs_review": self.needs_review,
            "quarantined": self.quarantined,
            "timeline": self.timeline,
            "sources": self.sources,
            "conflicts": [{"kind": c.kind, "detail": c.detail} for c in self.conflicts],
            "numbers": self.numbers,
            "toponyms": self.toponyms,
            "leader_id": self.leader_id,
            "summary": self.summary,
            "fact_ledger": self.fact_ledger or {},
        }


def build_event_card(leader, members: Optional[List] = None) -> EventCard:
    members = members or getattr(leader, "cluster_members", None) or [leader]
    ordered = sorted(members, key=lambda i: i.published_at or i.fetched_at)
    timeline = []
    for i in ordered:
        when = i.published_at or i.fetched_at
        timeline.append({
            "source": i.source_name,
            "source_type": i.source_type,
            "at": when.isoformat() if isinstance(when, datetime) else str(when),
            "title": (i.generated_headline or i.title)[:120],
            "url": i.url,
            "verified": bool(i.verified),
            "status": getattr(i, "verification_status", ""),
        })

    primary = ordered[0]
    official = next(
        (i for i in ordered if i.source_type == "official" and not i.is_synthetic),
        None,
    )
    primary_source = official.source_name if official else primary.source_name
    primary_url = official.url if official else primary.url

    ledger: FactLedger = build_fact_ledger(members)
    conflicts = [
        EventConflict(kind="number_mismatch", detail=d) for d in ledger.disputes
    ]

    if conflicts and not leader.needs_review:
        leader.needs_review = True
        if not leader.quarantined:
            leader.quarantined = True
            leader.quarantine_reason = conflicts[0].detail

    # прикрепляем ledger к лидеру для UI
    leader.fact_ledger = ledger.to_dict()

    return EventCard(
        event_id=leader.cluster_id or leader.id,
        headline=leader.generated_headline or leader.title,
        category=leader.category,
        primary_source=primary_source,
        primary_url=primary_url,
        confirmed=bool(leader.verified) and getattr(leader, "verification_status", "") in (
            "confirmed", "official",
        ),
        needs_review=bool(leader.needs_review),
        quarantined=bool(leader.quarantined),
        timeline=timeline,
        sources=list(dict.fromkeys(i.source_name for i in members)),
        conflicts=conflicts,
        numbers=list(leader.numbers_found or [])[:8],
        toponyms=list(leader.matched_toponyms or [])[:8],
        leader_id=leader.id,
        summary=leader.summary or "",
        fact_ledger=ledger.to_dict(),
    )


def build_all_event_cards(items: List) -> List[EventCard]:
    cards = [build_event_card(item) for item in items]
    cards.sort(key=lambda c: (not c.conflicts, c.quarantined, not c.confirmed))
    return cards
