#!/usr/bin/env python3
"""
editor.py
Контур решений редактора — превращение прогона в обучаемый fact-desk.

Примеры:
  python editor.py board
  python editor.py decide <news_id> publish
  python editor.py decide <news_id> reject --reason "слух"
  python editor.py kill source "ЧП Омск"
  python editor.py kill url "https://t.me/..."
  python editor.py decisions
  python editor.py metrics
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import webbrowser

from core.config import load_config
from utils.db import NewsDB


def _db(config_path: str) -> NewsDB:
    cfg = load_config(config_path)
    return NewsDB(os.path.join(cfg.general["data_dir"], "news_history.sqlite3"))


def cmd_decide(args):
    db = _db(args.config)
    try:
        row = db.get_news(args.news_id)
        if not row:
            print(f"Новость {args.news_id} не найдена в БД (сначала запустите пайплайн).")
            sys.exit(1)
        db.record_decision(
            decision=args.decision,
            news_id=args.news_id,
            url=row.get("url"),
            source_name=row.get("source_name"),
            reason=args.reason or "",
        )
        print(
            f"OK: {args.decision} · {row.get('title', '')[:60]} "
            f"· источник trust обновлён"
        )
        if args.decision == "reject":
            print(f"URL добавлен в kill-list: {row.get('url')}")
    finally:
        db.close()


def cmd_kill(args):
    db = _db(args.config)
    try:
        db.add_kill(args.kind, args.value, args.reason or "")
        print(f"Kill-list += {args.kind}:{args.value}")
    finally:
        db.close()


def cmd_decisions(args):
    db = _db(args.config)
    try:
        rows = db.recent_decisions(args.limit)
        print(json.dumps(rows, ensure_ascii=False, indent=2))
    finally:
        db.close()


def cmd_board(args):
    cfg = load_config(args.config)
    if args.live:
        print("Запуск живой доски: python board_server.py")
        print("http://127.0.0.1:8787/")
        if not args.no_open:
            import subprocess
            subprocess.Popen(
                [sys.executable, "board_server.py", "--config", args.config],
                cwd=os.path.dirname(os.path.abspath(__file__)) or ".",
            )
        return
    path = os.path.join(cfg.general["output_dir"], "editor_board_latest.html")
    if not os.path.isfile(path):
        print("Доска ещё не создана. Запустите: python main.py")
        sys.exit(1)
    print(path)
    if not args.no_open:
        webbrowser.open("file://" + os.path.abspath(path))


def cmd_metrics(args):
    db = _db(args.config)
    try:
        from utils.metrics import summarize_weekly
        weekly = summarize_weekly(db.weekly_metrics(7))
        print(json.dumps(weekly, ensure_ascii=False, indent=2))
        print("\nTrust источников:")
        print(json.dumps(db.source_trust_map(), ensure_ascii=False, indent=2))
        print("\nSilent:")
        print(json.dumps(db.silent_sources(), ensure_ascii=False, indent=2))
    finally:
        db.close()


def cmd_kills(args):
    db = _db(args.config)
    try:
        print(json.dumps(db.list_kills(), ensure_ascii=False, indent=2))
    finally:
        db.close()


def main():
    parser = argparse.ArgumentParser(description="Татарский Нерв — пульт редактора")
    parser.add_argument("--config", default="config/config.yaml")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("decide", help="publish|hold|reject")
    p.add_argument("news_id")
    p.add_argument("decision", choices=["publish", "hold", "reject"])
    p.add_argument("--reason", default="")
    p.set_defaults(func=cmd_decide)

    p = sub.add_parser("kill", help="Добавить в kill-list")
    p.add_argument("kind", choices=["url", "source", "fingerprint"])
    p.add_argument("value")
    p.add_argument("--reason", default="")
    p.set_defaults(func=cmd_kill)

    p = sub.add_parser("kills", help="Показать kill-list")
    p.set_defaults(func=cmd_kills)

    p = sub.add_parser("decisions", help="История решений")
    p.add_argument("--limit", type=int, default=30)
    p.set_defaults(func=cmd_decisions)

    p = sub.add_parser("board", help="Открыть доску выпуска")
    p.add_argument("--no-open", action="store_true")
    p.add_argument("--live", action="store_true", help="Запустить board_server с кнопками")
    p.set_defaults(func=cmd_board)

    p = sub.add_parser("metrics", help="Недельные метрики + trust")
    p.set_defaults(func=cmd_metrics)

    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
