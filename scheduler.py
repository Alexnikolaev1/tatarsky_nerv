#!/usr/bin/env python3
"""
scheduler.py
Автопрогон пайплайна по расписанию + утренний дайджест.

  python scheduler.py                  # по конфигу schedule.*
  python scheduler.py --once           # один прогон сейчас
  python scheduler.py --loop 3600      # каждые N секунд (простой режим)

Без внешних зависимостей (чистый цикл sleep). Для Windows Task Scheduler
смотрите README.
"""
from __future__ import annotations

import argparse
import logging
import sys
import time
from datetime import datetime, timedelta

from core.config import load_config
from core.logger import setup_logger
from core.orchestrator import run_pipeline
from core.timeutil import now_local


def _should_run_now(cfg: dict, last_run_date: str | None) -> bool:
    sched = cfg.get("schedule") or {}
    if not sched.get("enabled", False):
        return False
    tz = cfg["general"].get("timezone", "Asia/Novosibirsk")
    now = now_local(tz)
    times = sched.get("times") or ["07:30"]
    window_min = int(sched.get("window_minutes", 8))
    today = now.strftime("%Y-%m-%d")
    for t in times:
        try:
            hh, mm = map(int, t.split(":"))
        except ValueError:
            continue
        target = now.replace(hour=hh, minute=mm, second=0, microsecond=0)
        delta = abs((now - target).total_seconds()) / 60.0
        if delta <= window_min:
            key = f"{today}T{t}"
            if last_run_date == key:
                return False
            return True
    return False


def run_once(config_path: str) -> dict:
    cfg = load_config(config_path)
    logger = setup_logger(
        log_dir=cfg.general["log_dir"],
        level=cfg.general.get("log_level", "INFO"),
    )
    tz = cfg.general.get("timezone", "Asia/Novosibirsk")
    logger.info("Scheduler: одиночный прогон")
    # для дайджеста имеет смысл включить отправку, если настроено
    return run_pipeline(config=cfg, run_date=now_local(tz))


def loop_schedule(config_path: str, poll_seconds: int = 60):
    cfg = load_config(config_path)
    logger = setup_logger(
        log_dir=cfg.general["log_dir"],
        level=cfg.general.get("log_level", "INFO"),
    )
    last_key = None
    logger.info(
        "Scheduler: активен, poll=%ds, times=%s",
        poll_seconds,
        (cfg.raw.get("schedule") or {}).get("times"),
    )
    while True:
        cfg = load_config(config_path)
        if _should_run_now(cfg.raw, last_key):
            tz = cfg.general.get("timezone", "Asia/Novosibirsk")
            now = now_local(tz)
            # запомнить ключ всех times попавших в окно
            times = (cfg.raw.get("schedule") or {}).get("times") or ["07:30"]
            for t in times:
                try:
                    hh, mm = map(int, t.split(":"))
                except ValueError:
                    continue
                target = now.replace(hour=hh, minute=mm, second=0, microsecond=0)
                if abs((now - target).total_seconds()) / 60.0 <= int(
                    (cfg.raw.get("schedule") or {}).get("window_minutes", 8)
                ):
                    last_key = f"{now.strftime('%Y-%m-%d')}T{t}"
                    break
            try:
                result = run_pipeline(config=cfg, run_date=now)
                logger.info(
                    "Scheduler: готово, выпуск=%s доска=%s",
                    result.get("docx_path"),
                    result.get("board_path"),
                )
            except Exception as exc:  # noqa: BLE001
                logger.exception("Scheduler: ошибка прогона: %s", exc)
        time.sleep(poll_seconds)


def loop_interval(config_path: str, seconds: int):
    logger = setup_logger()
    logger.info("Scheduler: интервал %d сек", seconds)
    while True:
        try:
            run_once(config_path)
        except Exception as exc:  # noqa: BLE001
            logger.exception("Scheduler interval error: %s", exc)
        time.sleep(seconds)


def main():
    parser = argparse.ArgumentParser(description="Татарский Нерв — планировщик")
    parser.add_argument("--config", default="config/config.yaml")
    parser.add_argument("--once", action="store_true")
    parser.add_argument("--loop", type=int, default=None, help="Интервал в секундах")
    parser.add_argument("--poll", type=int, default=60, help="Опрос часов для schedule.times")
    args = parser.parse_args()

    if args.once:
        result = run_once(args.config)
        print(json_safe_summary(result))
        return
    if args.loop:
        loop_interval(args.config, args.loop)
        return
    loop_schedule(args.config, poll_seconds=args.poll)


def json_safe_summary(result: dict) -> str:
    return (
        f"items={len(result.get('items') or [])} "
        f"docx={result.get('docx_path')} "
        f"board={result.get('board_path')} "
        f"digest={result.get('digest_path')}"
    )


if __name__ == "__main__":
    main()
