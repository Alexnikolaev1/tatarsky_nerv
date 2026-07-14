"""
core/provenance.py
Цифровой след фактов: откуда каждая ключевая цифра и кто что утверждает.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional

_FACT_RE = re.compile(
    r"(?P<num>\d+(?:[.,]\d+)?)\s*"
    r"(?P<unit>погибл?\w*|пострадал\w*|ранен\w*|человек|чел\.|га|млн|тыс\.?|руб\.?|км|%)?",
    re.IGNORECASE,
)

_UNIT_NORM = {
    "погиб": "погибли",
    "постра": "пострадали",
    "ранен": "ранены",
    "челове": "человек",
    "чел": "человек",
    "га": "га",
    "млн": "млн",
    "тыс": "тыс",
    "руб": "руб",
    "км": "км",
    "%": "%",
}


def _norm_unit(u: Optional[str]) -> str:
    if not u:
        return "число"
    ul = u.lower()
    for k, v in _UNIT_NORM.items():
        if ul.startswith(k):
            return v
    return ul[:12]


@dataclass
class FactClaim:
    value: float
    unit: str
    source_name: str
    source_type: str
    url: str
    snippet: str
    published_at: Optional[str] = None

    def to_dict(self) -> dict:
        return {
            "value": self.value,
            "unit": self.unit,
            "source_name": self.source_name,
            "source_type": self.source_type,
            "url": self.url,
            "snippet": self.snippet,
            "published_at": self.published_at,
        }


@dataclass
class FactLedger:
    """Свод утверждений по событию: unit -> claims."""
    claims_by_unit: Dict[str, List[FactClaim]] = field(default_factory=dict)
    disputes: List[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "claims": {
                unit: [c.to_dict() for c in claims]
                for unit, claims in self.claims_by_unit.items()
            },
            "disputes": self.disputes,
        }


def extract_claims_from_item(item) -> List[FactClaim]:
    text = f"{item.title}\n{item.text}"
    claims = []
    for m in _FACT_RE.finditer(text):
        raw = m.group("num")
        try:
            val = float(raw.replace(",", "."))
        except ValueError:
            continue
        unit = _norm_unit(m.group("unit"))
        start = max(0, m.start() - 40)
        end = min(len(text), m.end() + 40)
        snippet = " ".join(text[start:end].split())
        pub = None
        if item.published_at:
            pub = item.published_at.isoformat()
        claims.append(
            FactClaim(
                value=val,
                unit=unit,
                source_name=item.source_name,
                source_type=item.source_type,
                url=item.url or "",
                snippet=snippet[:160],
                published_at=pub,
            )
        )
    return claims


def build_fact_ledger(members: List) -> FactLedger:
    ledger = FactLedger()
    for item in members:
        for claim in extract_claims_from_item(item):
            # пропускаем «шумные» голые числа без единицы, кроме крупных
            if claim.unit == "число" and claim.value < 10:
                continue
            ledger.claims_by_unit.setdefault(claim.unit, []).append(claim)

    for unit, claims in ledger.claims_by_unit.items():
        if unit in ("погибли", "пострадали", "ранены", "человек") or True:
            values = {round(c.value, 2) for c in claims}
            if len(values) >= 2 and unit != "число":
                detail = f"Спор по «{unit}»: " + "; ".join(
                    f"{c.source_name}={c.value:g}" for c in claims
                )
                ledger.disputes.append(detail)
    return ledger
