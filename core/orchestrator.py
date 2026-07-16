"""
core/orchestrator.py
Полный fact-desk пайплайн «Татарский Нерв».
"""
from __future__ import annotations

import logging
import os
import time
from datetime import datetime
from typing import List, Optional

from collectors.base import collect_all_parallel, ensure_collectors_loaded
from core.config import AppConfig, PipelineOptions, load_config
from core.events import build_all_event_cards
from core.pipeline import PipelineContext, run_stages
from core.ranking import apply_ranking
from core.timeutil import now_local
from filters.clustering import apply_clustering
from filters.editorial import apply_editorial_gates
from filters.freshness import apply_freshness_filter
from filters.geo import apply_geo_filter, load_geo_weights
from filters.verification import apply_verification
from processors.classifier import apply_classification
from processors.llm_assist import enrich_with_llm
from processors.sentiment import apply_sentiment_and_virality, negativity_ratio
from processors.summarizer import process_summaries
from publisher.audio_builder import build_audio_digest
from publisher.board_state import dump_board_state
from publisher.docx_builder import build_docx_issue
from publisher.editor_board import build_editor_board
from publisher.infographics import build_all_charts
from publisher.live_board import render_live_board_html
from publisher.report import build_run_report
from publisher.social_cards import build_all_social_cards
from publisher.telegram_digest import build_digest_text, send_telegram_digest
from utils.db import NewsDB
from utils.metrics import compute_run_metrics, write_metrics

logger = logging.getLogger("tatarsky_nerv")


def _stage_collect(ctx: PipelineContext) -> None:
    ensure_collectors_loaded()
    cfg: AppConfig = ctx.config
    sources: List[dict] = []
    sources += cfg.filter_sources(cfg.official_sources())
    sources += cfg.filter_sources(cfg.social_html_sources())
    sources += cfg.filter_sources(cfg.telegram_sources())
    sources += cfg.filter_sources(cfg.vk_sources())

    workers = cfg.options.max_workers
    t0 = time.perf_counter()
    items, per_source, health = collect_all_parallel(
        sources, app_config=cfg, max_workers=workers
    )
    ctx.items = items
    ctx.artifacts["collect_per_source"] = per_source
    ctx.artifacts["source_health"] = {
        n: h["status"] for n, h in health.items()
    }
    ctx.artifacts["source_health_detail"] = health
    ctx.artifacts["_stage_extras"] = {
        "per_source": per_source,
        "workers": workers,
        "wall_sec": round(time.perf_counter() - t0, 3),
    }


def _stage_freshness(ctx: PipelineContext) -> None:
    general = ctx.config.general
    db_path = os.path.join(general["data_dir"], "news_history.sqlite3")
    ctx.db = NewsDB(db_path)

    # пишем health источников
    detail = ctx.artifacts.get("source_health_detail") or {}
    for name, h in detail.items():
        try:
            ctx.db.record_source_result(
                name, h.get("status", "empty"), h.get("count", 0), h.get("error")
            )
        except Exception as exc:  # noqa: BLE001
            logger.debug("source health write: %s", exc)

    ctx.items = apply_freshness_filter(
        ctx.items,
        freshness_hours=general["freshness_hours"],
        db=ctx.db,
        similarity_threshold=general["duplicate_similarity_threshold"],
        now=ctx.run_date,
    )


def _stage_geo(ctx: PipelineContext) -> None:
    ctx.geo_weights = load_geo_weights(ctx.config.geo["weights_file"])
    ctx.items = apply_geo_filter(
        ctx.items,
        ctx.geo_weights,
        drop_if_score_leq=ctx.config.geo.get("drop_if_score_leq", 0),
    )


def _stage_verification(ctx: PipelineContext) -> None:
    pipe = ctx.config.pipeline
    ctx.items = apply_verification(
        ctx.items,
        db=ctx.db,
        history_days=int(pipe.get("verify_against_history_days", 7)),
        similarity_threshold=float(pipe.get("confirmation_similarity", 0.65)),
    )


def _stage_summarize(ctx: PipelineContext) -> None:
    ctx.items = process_summaries(ctx.items)


def _stage_classify(ctx: PipelineContext) -> None:
    ctx.items = apply_classification(ctx.items, ctx.config.categories)


def _stage_sentiment(ctx: PipelineContext) -> None:
    ctx.items = apply_sentiment_and_virality(ctx.items)


def _stage_cluster(ctx: PipelineContext) -> None:
    if not ctx.config.pipeline.get("enable_clustering", True):
        for item in ctx.items:
            item.cluster_members = [item]
        return
    threshold = ctx.config.general.get("cluster_similarity_threshold", 0.72)
    before = len(ctx.items)
    ctx.items = apply_clustering(ctx.items, similarity_threshold=threshold)
    ctx.artifacts["_stage_extras"] = {
        "events": len(ctx.items),
        "merged": max(before - len(ctx.items), 0),
    }


def _stage_editorial(ctx: PipelineContext) -> None:
    pipe = ctx.config.pipeline
    kill = ctx.config.raw.get("kill_list") or {}
    kept, health = apply_editorial_gates(
        ctx.items,
        pipe,
        db=ctx.db,
        kill_sources=kill.get("sources") or [],
        kill_urls=kill.get("urls") or [],
    )
    ctx.items = kept
    ctx.artifacts["editorial_health"] = health
    ctx.artifacts["_stage_extras"] = health


def _stage_events(ctx: PipelineContext) -> None:
    cards = build_all_event_cards(ctx.items)
    ctx.artifacts["events"] = cards
    conflicts = sum(len(c.conflicts) for c in cards)
    ctx.artifacts["_stage_extras"] = {
        "events": len(cards),
        "conflicts": conflicts,
    }


def _stage_llm(ctx: PipelineContext) -> None:
    ctx.items = enrich_with_llm(ctx.items, ctx.config.raw)


def _stage_rank(ctx: PipelineContext) -> None:
    if not ctx.config.pipeline.get("enable_ranking", True):
        return
    official_names = {s["name"] for s in ctx.config.raw.get("official_sources", [])}
    trust = {}
    if ctx.db is not None:
        try:
            trust = ctx.db.source_trust_map()
        except Exception:  # noqa: BLE001
            trust = {}
    ctx.items = apply_ranking(
        ctx.items, official_names, now=ctx.run_date, trust_map=trust
    )


def _stage_persist(ctx: PipelineContext) -> None:
    if ctx.config.options.dry_run:
        logger.info("dry-run: пропуск записи в БД")
        return
    if ctx.db is None:
        return
    for item in ctx.items:
        ctx.db.insert(item, embedding=getattr(item, "_embedding", None))


def _publishable(items: List) -> List:
    return [i for i in items if not getattr(i, "quarantined", False)]


def _stage_publish(ctx: PipelineContext) -> None:
    opts: PipelineOptions = ctx.config.options
    if opts.dry_run or opts.skip_publish:
        logger.info("Публикация пропущена (dry-run / skip_publish)")
        return

    general = ctx.config.general
    items = ctx.items
    open_items = _publishable(items)
    events = ctx.artifacts.get("events") or []
    silent = []
    if ctx.db is not None:
        try:
            silent = ctx.db.silent_sources(
                hours=int(ctx.config.pipeline.get("silent_source_hours", 36))
            )
        except Exception:  # noqa: BLE001
            silent = []
    ctx.artifacts["silent_sources"] = silent

    neg_ratio = negativity_ratio(items)
    negativity_warning = neg_ratio > 0.7
    ctx.artifacts["negativity_ratio"] = neg_ratio
    ctx.artifacts["negativity_warning"] = negativity_warning

    docx_path = build_docx_issue(
        items,
        newspaper_name=general["newspaper_name"],
        output_dir=general["output_dir"],
        issue_date=ctx.run_date,
        issue_number=_compute_issue_number(general["output_dir"]),
        negativity_warning=negativity_warning,
    )
    ctx.artifacts["docx_path"] = docx_path

    if not opts.skip_audio:
        ctx.artifacts["audio_path"] = build_audio_digest(
            open_items, general["output_dir"], ctx.run_date
        )
    if not opts.skip_cards:
        ctx.artifacts["social_card_paths"] = build_all_social_cards(
            open_items,
            os.path.join(general["output_dir"], "social_cards"),
            general["newspaper_name"],
        )
    if not opts.skip_charts:
        ctx.artifacts["chart_paths"] = build_all_charts(
            open_items, os.path.join(general["output_dir"], "charts")
        )

    board_path = build_editor_board(
        items=items,
        events=events,
        output_dir=general["output_dir"],
        newspaper_name=general["newspaper_name"],
        run_date=ctx.run_date,
        health=ctx.artifacts.get("editorial_health"),
        silent_sources=silent,
    )
    ctx.artifacts["board_path"] = board_path

    audit = []
    if ctx.db is not None:
        try:
            audit = ctx.db.recent_decisions(40)
        except Exception:  # noqa: BLE001
            audit = []

    state_path = dump_board_state(
        items=items,
        events=events,
        output_dir=general["output_dir"],
        newspaper_name=general["newspaper_name"],
        run_date=ctx.run_date,
        health=ctx.artifacts.get("editorial_health"),
        silent_sources=silent,
        audit=audit,
        source_health=ctx.artifacts.get("source_health_detail"),
        diagnostics={
            "items": len(items),
            "collect_per_source": ctx.artifacts.get("collect_per_source") or {},
            "stopped_after": ctx.artifacts.get("stopped_after"),
        },
    )
    ctx.artifacts["board_state_path"] = state_path

    # статическая live-разметка (кнопки заработают через board_server)
    try:
        from publisher.board_state import load_board_state
        state = load_board_state(general["output_dir"]) or {}
        live_html = render_live_board_html(state, live=False)
        live_path = os.path.join(general["output_dir"], "editor_board_live.html")
        with open(live_path, "w", encoding="utf-8") as f:
            f.write(live_html)
        ctx.artifacts["live_board_path"] = live_path
    except Exception as exc:  # noqa: BLE001
        logger.debug("live board html: %s", exc)

    if ctx.db is not None:
        try:
            ctx.db.record_audit(
                action="pipeline_publish",
                detail=f"items={len(items)} quarantine={sum(1 for i in items if i.quarantined)}",
                actor="orchestrator",
            )
        except Exception:  # noqa: BLE001
            pass

    digest_text = build_digest_text(
        items,
        general["newspaper_name"],
        events=events,
        silent_sources=silent,
    )
    digest_file = os.path.join(
        general["output_dir"], f"digest_{ctx.run_date.strftime('%Y-%m-%d')}.txt"
    )
    with open(digest_file, "w", encoding="utf-8") as f:
        f.write(digest_text)
    ctx.artifacts["digest_path"] = digest_file
    send_telegram_digest(digest_text, ctx.config.raw)

    metrics = compute_run_metrics(
        items,
        ctx.stats,
        events,
        ctx.artifacts.get("editorial_health") or {},
        silent_sources=silent,
    )
    ctx.artifacts["metrics_path"] = write_metrics(
        metrics, general["output_dir"], ctx.run_date, db=ctx.db
    )

    if ctx.config.pipeline.get("write_run_report", True):
        ctx.artifacts["report_path"] = build_run_report(
            items=items,
            stats=ctx.stats,
            artifacts=ctx.artifacts,
            run_date=ctx.run_date,
            output_dir=general["output_dir"],
            negativity_ratio=neg_ratio,
        )


def _compute_issue_number(output_dir: str) -> int:
    if not os.path.isdir(output_dir):
        return 1
    existing = [f for f in os.listdir(output_dir) if f.endswith(".docx")]
    return len(existing) + 1


def run_pipeline(
    config_path: str = "config/config.yaml",
    run_date: Optional[datetime] = None,
    options: Optional[PipelineOptions] = None,
    config: Optional[AppConfig] = None,
) -> dict:
    app_cfg = config or load_config(config_path)
    if options is not None:
        app_cfg.options = options

    general = app_cfg.general
    tz = general.get("timezone", "Asia/Novosibirsk")
    run_date = run_date or now_local(tz)

    os.makedirs(general["log_dir"], exist_ok=True)
    os.makedirs(general["data_dir"], exist_ok=True)
    os.makedirs(general["output_dir"], exist_ok=True)

    logger.info("=== «Татарский Нерв» fact-desk · %s (TZ %s) ===", run_date.date(), tz)

    ctx = PipelineContext(config=app_cfg, run_date=run_date)

    stages = [
        ("collect", _stage_collect),
        ("freshness", _stage_freshness),
        ("geo", _stage_geo),
        ("verification", _stage_verification),
        ("summarize", _stage_summarize),
        ("classify", _stage_classify),
        ("sentiment", _stage_sentiment),
        ("cluster", _stage_cluster),
        ("editorial", _stage_editorial),
        ("events", _stage_events),
        ("llm", _stage_llm),
        ("rank", _stage_rank),
        ("persist", _stage_persist),
        ("publish", _stage_publish),
    ]

    try:
        for name, fn in stages:
            run_stages(ctx, [(name, fn)])
            if name in ("collect", "freshness", "geo", "editorial") and not ctx.items:
                logger.warning(
                    "После стадии [%s] новостей не осталось — сохраняем пустую доску с диагностикой.",
                    name,
                )
                ctx.artifacts["stopped_after"] = name
                break
    finally:
        # Всегда пишем snapshot доски (даже при 0 новостей), иначе UI «молчит»
        try:
            _dump_board_even_if_empty(ctx)
        except Exception as exc:  # noqa: BLE001
            logger.warning("Не удалось сохранить board_state: %s", exc)
        if ctx.db is not None:
            try:
                ctx.db.close()
            except Exception:  # noqa: BLE001
                pass

    logger.info(
        "=== Готово. В выпуске: %d · доска: %s ===",
        len(ctx.items),
        ctx.artifacts.get("board_path") or ctx.artifacts.get("board_state_path"),
    )

    return {
        "items": ctx.items,
        "events": ctx.artifacts.get("events"),
        "docx_path": ctx.artifacts.get("docx_path"),
        "audio_path": ctx.artifacts.get("audio_path"),
        "social_card_paths": ctx.artifacts.get("social_card_paths", []),
        "chart_paths": ctx.artifacts.get("chart_paths", []),
        "report_path": ctx.artifacts.get("report_path"),
        "board_path": ctx.artifacts.get("board_path"),
        "board_state_path": ctx.artifacts.get("board_state_path"),
        "digest_path": ctx.artifacts.get("digest_path"),
        "metrics_path": ctx.artifacts.get("metrics_path"),
        "negativity_warning": ctx.artifacts.get("negativity_warning", False),
        "editorial_health": ctx.artifacts.get("editorial_health", {}),
        "silent_sources": ctx.artifacts.get("silent_sources", []),
        "stopped_after": ctx.artifacts.get("stopped_after"),
        "collect_per_source": ctx.artifacts.get("collect_per_source"),
        "stats": [s.to_dict() for s in ctx.stats],
    }


def _dump_board_even_if_empty(ctx: PipelineContext) -> None:
    """Если publish не дошёл — всё равно обновить board_state_latest.json."""
    if ctx.artifacts.get("board_state_path"):
        return
    general = ctx.config.general
    silent = ctx.artifacts.get("silent_sources") or []
    audit = []
    if ctx.db is not None:
        try:
            audit = ctx.db.recent_decisions(40)
        except Exception:  # noqa: BLE001
            audit = []
    path = dump_board_state(
        items=ctx.items or [],
        events=ctx.artifacts.get("events") or [],
        output_dir=general["output_dir"],
        newspaper_name=general["newspaper_name"],
        run_date=ctx.run_date,
        health=ctx.artifacts.get("editorial_health"),
        silent_sources=silent,
        audit=audit,
        source_health=ctx.artifacts.get("source_health_detail"),
        diagnostics={
            "items": len(ctx.items or []),
            "collect_per_source": ctx.artifacts.get("collect_per_source") or {},
            "stopped_after": ctx.artifacts.get("stopped_after"),
            "hint": _empty_hint(ctx),
        },
    )
    ctx.artifacts["board_state_path"] = path


def _empty_hint(ctx: PipelineContext) -> str:
    detail = ctx.artifacts.get("source_health_detail") or {}
    if not detail:
        return "Сбор не стартовал или источники не настроены."
    errors = [f"{n}: {h.get('error')}" for n, h in detail.items() if h.get("status") == "error"]
    ok = sum(1 for h in detail.values() if h.get("status") == "ok")
    if ok == 0 and errors:
        return (
            "Ни один источник не отдал новости. "
            "Проверьте TG_API_ID/TG_API_HASH, VK_TOKEN и доступность госпорталов с Railway. "
            + "; ".join(errors[:3])
        )
    if ctx.artifacts.get("stopped_after") == "geo":
        return "Собрали новости, но гео-фильтр всё отсёк. Ослабьте drop_if_score_leq или проверьте toponyms."
    if ctx.artifacts.get("stopped_after") == "freshness":
        return "Собрали новости, но все старше freshness_hours или дубли."
    if ok > 0 and not ctx.items:
        return f"Источники ok={ok}, но после фильтров пусто (стадия {ctx.artifacts.get('stopped_after')})."
    return ""


__all__ = ["load_config", "run_pipeline", "AppConfig", "PipelineOptions"]
