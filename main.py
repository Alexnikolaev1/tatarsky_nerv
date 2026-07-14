#!/usr/bin/env python3
"""
main.py
Точка входа «Татарский Нерв» v2.

Примеры:
    python main.py
    python main.py --date 2026-07-13
    python main.py --allow-synthetic --print-stats   # отладка с демо-данными
    python main.py --dry-run --only-source "МЧС по Новосибирской области"
"""
from __future__ import annotations

import argparse
import json
import sys

from core.config import PipelineOptions, load_config
from core.logger import setup_logger
from core.orchestrator import run_pipeline
from core.timeutil import now_local, parse_run_date


def parse_args():
    parser = argparse.ArgumentParser(
        description="Татарский Нерв — интеллектуальный комбайн районных новостей"
    )
    parser.add_argument(
        "--date", type=str, default=None,
        help="Дата прогона YYYY-MM-DD (локальный полдень редакции)",
    )
    parser.add_argument(
        "--config", type=str, default="config/config.yaml",
        help="Путь к конфигурации",
    )
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--skip-publish", action="store_true")
    parser.add_argument("--skip-audio", action="store_true")
    parser.add_argument("--skip-cards", action="store_true")
    parser.add_argument("--skip-charts", action="store_true")
    parser.add_argument(
        "--allow-synthetic", action="store_true",
        help="Разрешить демо/заглушки (только отладка)",
    )
    parser.add_argument("--workers", type=int, default=None)
    parser.add_argument(
        "--only-source", action="append", dest="only_sources",
    )
    parser.add_argument("--print-stats", action="store_true")
    return parser.parse_args()


def main():
    args = parse_args()

    try:
        config = load_config(args.config)
        logger = setup_logger(
            log_dir=config.general["log_dir"],
            level=config.general.get("log_level", "INFO"),
        )
    except Exception as exc:  # noqa: BLE001
        logger = setup_logger()
        logger.error("Не удалось прочитать конфиг '%s': %s", args.config, exc)
        sys.exit(1)

    tz = config.general.get("timezone", "Asia/Novosibirsk")
    if args.date:
        try:
            run_date = parse_run_date(args.date, tz)
        except ValueError:
            print(
                f"Некорректный формат даты: {args.date}. Ожидается YYYY-MM-DD.",
                file=sys.stderr,
            )
            sys.exit(1)
    else:
        run_date = now_local(tz)

    if args.allow_synthetic:
        config.raw.setdefault("pipeline", {})["allow_synthetic"] = True

    options = PipelineOptions(
        dry_run=args.dry_run,
        skip_publish=args.skip_publish,
        skip_audio=args.skip_audio,
        skip_cards=args.skip_cards,
        skip_charts=args.skip_charts,
        max_workers=args.workers or config.options.max_workers,
        only_sources=args.only_sources,
    )
    config.options = options

    logger.info("Старт main.py · дата=%s · dry_run=%s", run_date.date(), options.dry_run)

    try:
        result = run_pipeline(config=config, run_date=run_date)
    except Exception as exc:  # noqa: BLE001
        logger.exception("Критическая ошибка пайплайна: %s", exc)
        sys.exit(1)

    if args.print_stats and result.get("stats"):
        print(json.dumps(result["stats"], ensure_ascii=False, indent=2))

    health = result.get("editorial_health") or {}
    if health:
        print(
            f"Редполитика: synthetic−{health.get('dropped_synthetic', 0)}, "
            f"карантин={health.get('quarantined', 0)}, "
            f"офиц.={health.get('official_count', 0)}"
        )

    if result.get("docx_path") or result.get("board_path"):
        if result.get("docx_path"):
            print(f"\nГотово! Выпуск: {result['docx_path']}")
        if result.get("board_path"):
            print(f"Доска: {result['board_path']}")
            print("  → python editor.py board")
        if result.get("digest_path"):
            print(f"Дайджест: {result['digest_path']}")
        if result.get("metrics_path"):
            print(f"Метрики: {result['metrics_path']}")
        if result.get("report_path"):
            print(f"Отчёт: {result['report_path']}")
        print(f"Новостей в выпуске: {len(result.get('items') or [])}")
    elif options.dry_run or options.skip_publish:
        print(f"\nDry-run/skip: новостей после фильтров: {len(result.get('items') or [])}")
    else:
        print(
            "\nВыпуск не создан — ни одна новость не прошла фильтры. "
            "См. logs/pipeline.log"
        )


if __name__ == "__main__":
    main()
