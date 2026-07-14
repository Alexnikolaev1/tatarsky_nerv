"""
core/pipeline.py
Скелет пайплайна: именованные стадии, контекст прогона, метрики.

Каждая стадия — callable(ctx) -> None, мутирующий PipelineContext.
Это даёт:
  - прозрачный порядок этапов в оркестраторе,
  - единый сбор статистики (сколько отсеяно на каждом шаге),
  - возможность пропускать стадии через CLI/конфиг.
"""
from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Callable, Dict, List, Optional

from core.news_item import NewsItem

logger = logging.getLogger("tatarsky_nerv")

StageFn = Callable[["PipelineContext"], None]


@dataclass
class StageStat:
    name: str
    input_count: int = 0
    output_count: int = 0
    dropped: int = 0
    duration_sec: float = 0.0
    extras: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "input": self.input_count,
            "output": self.output_count,
            "dropped": self.dropped,
            "duration_sec": round(self.duration_sec, 3),
            **self.extras,
        }


@dataclass
class PipelineContext:
    """Общее состояние одного прогона. Стадии читают/пишут сюда."""
    config: Any  # AppConfig
    run_date: datetime
    items: List[NewsItem] = field(default_factory=list)
    stats: List[StageStat] = field(default_factory=list)
    artifacts: Dict[str, Any] = field(default_factory=dict)
    db: Any = None
    geo_weights: Optional[dict] = None
    started_at: datetime = field(default_factory=datetime.utcnow)

    def record_stage(
        self,
        name: str,
        before: int,
        after: int,
        duration: float,
        **extras: Any,
    ) -> None:
        stat = StageStat(
            name=name,
            input_count=before,
            output_count=after,
            dropped=max(before - after, 0),
            duration_sec=duration,
            extras=extras,
        )
        self.stats.append(stat)
        logger.info(
            "Стадия [%s]: %d -> %d (-%d) за %.2fs",
            name, before, after, stat.dropped, duration,
        )


def run_stage(name: str, ctx: PipelineContext, fn: StageFn) -> None:
    before = len(ctx.items)
    ctx.artifacts.pop("_stage_extras", None)
    t0 = time.perf_counter()
    try:
        fn(ctx)
    except Exception:
        logger.exception("Стадия [%s] упала", name)
        raise
    duration = time.perf_counter() - t0
    extras = ctx.artifacts.pop("_stage_extras", {}) or {}
    ctx.record_stage(name, before, len(ctx.items), duration, **extras)


def run_stages(ctx: PipelineContext, stages: List[tuple]) -> PipelineContext:
    """stages: list of (name, StageFn)."""
    for name, fn in stages:
        run_stage(name, ctx, fn)
    return ctx
