#!/usr/bin/env python3
"""
board_server.py
Живая доска редактора с кнопками Publish / Hold / Reject.

Локально:
  python board_server.py
  python board_server.py --port 8787

Railway / cloud:
  HOST=0.0.0.0 PORT=$PORT BOARD_PASSWORD=... python board_server.py --no-open
  (+ Volume на NERV_HOME=/data)
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

ROOT = os.path.dirname(os.path.abspath(__file__))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from core.config import load_config
from core.runtime import (
    auth_required,
    board_bind,
    board_credentials,
    check_authorization,
    ensure_board_security,
    health_payload,
    maybe_start_inline_scheduler,
    www_authenticate_header,
)
from publisher.board_state import load_board_state
from publisher.live_board import render_live_board_html
from utils.db import NewsDB


def _paths(config_path: str):
    cfg = load_config(config_path)
    out = cfg.general["output_dir"]
    db = os.path.join(cfg.general["data_dir"], "news_history.sqlite3")
    return cfg, out, db


class BoardHandler(BaseHTTPRequestHandler):
    config_path = "config/config.yaml"
    require_auth = False

    def log_message(self, fmt, *args):
        sys.stderr.write("[board] " + (fmt % args) + "\n")

    def _unauthorized(self):
        body = b'{"error":"unauthorized"}'
        self.send_response(401)
        self.send_header("WWW-Authenticate", www_authenticate_header())
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _authorized(self) -> bool:
        if not self.require_auth:
            return True
        auth = self.headers.get("Authorization", "")
        token = self.headers.get("X-Board-Token", "")
        return check_authorization(auth, token)

    def _json(self, code: int, payload: dict):
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _html(self, code: int, body: str):
        raw = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _read_json(self) -> dict:
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0:
            return {}
        return json.loads(self.rfile.read(length).decode("utf-8"))

    def do_GET(self):
        path = urlparse(self.path).path

        # health — без auth (Railway healthcheck)
        if path in ("/healthz", "/health", "/ready"):
            try:
                cfg, out_dir, db_path = _paths(self.config_path)
                payload = health_payload(cfg.raw)
                payload["board_items"] = 0
                state = load_board_state(out_dir) or {}
                payload["board_items"] = len(state.get("items") or [])
                payload["db_exists"] = os.path.isfile(db_path)
                self._json(200, payload)
            except Exception as exc:  # noqa: BLE001
                self._json(503, {"ok": False, "error": str(exc)})
            return

        if not self._authorized():
            self._unauthorized()
            return

        cfg, out_dir, db_path = _paths(self.config_path)

        if path in ("/", "/board"):
            state = load_board_state(out_dir) or {
                "newspaper_name": cfg.general["newspaper_name"],
                "items": [],
                "events": [],
                "audit": [],
                "health": {},
                "run_date": "",
            }
            db = NewsDB(db_path)
            try:
                state["audit"] = db.recent_decisions(40)
            finally:
                db.close()
            self._html(200, render_live_board_html(state, live=True))
            return

        if path == "/api/state":
            state = load_board_state(out_dir) or {}
            self._json(200, state)
            return

        if path == "/api/audit":
            db = NewsDB(db_path)
            try:
                self._json(200, {"decisions": db.recent_decisions(100), "kills": db.list_kills()})
            finally:
                db.close()
            return

        self._json(404, {"error": "not found"})

    def do_POST(self):
        if not self._authorized():
            self._unauthorized()
            return

        path = urlparse(self.path).path
        cfg, out_dir, db_path = _paths(self.config_path)

        if path == "/api/decide":
            body = self._read_json()
            news_id = body.get("news_id")
            decision = body.get("decision")
            reason = body.get("reason") or ""
            if decision not in ("publish", "hold", "reject") or not news_id:
                self._json(400, {"error": "news_id + decision required"})
                return
            db = NewsDB(db_path)
            try:
                row = db.get_news(news_id)
                if not row:
                    state = load_board_state(out_dir) or {}
                    snap = next((i for i in state.get("items", []) if i.get("id") == news_id), None)
                    if not snap:
                        self._json(404, {"error": "news not found"})
                        return
                    db.record_decision(
                        decision=decision,
                        news_id=news_id,
                        url=snap.get("url"),
                        source_name=snap.get("source_name"),
                        reason=reason,
                    )
                    snap["editorial_decision"] = decision
                    if decision == "publish":
                        snap["quarantined"] = False
                    elif decision == "reject":
                        snap["quarantined"] = True
                    path_state = os.path.join(out_dir, "board_state_latest.json")
                    with open(path_state, "w", encoding="utf-8") as f:
                        json.dump(state, f, ensure_ascii=False, indent=2)
                else:
                    db.record_decision(
                        decision=decision,
                        news_id=news_id,
                        url=row.get("url"),
                        source_name=row.get("source_name"),
                        reason=reason,
                    )
                    state = load_board_state(out_dir) or {"items": []}
                    for it in state.get("items") or []:
                        if it.get("id") == news_id:
                            it["editorial_decision"] = decision
                            if decision == "publish":
                                it["quarantined"] = False
                                it["needs_review"] = False
                            elif decision == "reject":
                                it["quarantined"] = True
                            break
                    with open(os.path.join(out_dir, "board_state_latest.json"), "w", encoding="utf-8") as f:
                        json.dump(state, f, ensure_ascii=False, indent=2)
                db.record_audit(
                    action=f"decide:{decision}",
                    news_id=news_id,
                    detail=reason,
                    actor="editor_board",
                )
            finally:
                db.close()
            self._json(200, {"ok": True, "decision": decision, "news_id": news_id})
            return

        if path == "/api/run":
            def _run():
                from core.orchestrator import run_pipeline
                from core.timeutil import now_local

                run_pipeline(
                    config_path=self.config_path,
                    run_date=now_local(cfg.general.get("timezone", "Asia/Novosibirsk")),
                )

            threading.Thread(target=_run, daemon=True).start()
            self._json(202, {"ok": True, "message": "pipeline started"})
            return

        self._json(404, {"error": "not found"})


def main():
    env_host, env_port = board_bind()
    parser = argparse.ArgumentParser(description="Татарский Нерв — живая доска")
    parser.add_argument("--config", default=os.environ.get("NERV_CONFIG", "config/config.yaml"))
    parser.add_argument("--host", default=env_host)
    parser.add_argument("--port", type=int, default=env_port)
    parser.add_argument("--no-open", action="store_true",
                        default=bool(os.environ.get("PORT") or os.environ.get("RAILWAY_ENVIRONMENT")))
    args = parser.parse_args()

    ensure_board_security(args.host)
    BoardHandler.config_path = args.config
    BoardHandler.require_auth = auth_required(args.host)

    # прогрев путей / volume
    load_config(args.config)
    maybe_start_inline_scheduler(args.config)

    server = ThreadingHTTPServer((args.host, args.port), BoardHandler)
    url = f"http://{args.host}:{args.port}/"
    user, password, token = board_credentials()
    print(f"Fact-desk board: {url}")
    if BoardHandler.require_auth:
        modes = []
        if password:
            modes.append(f"basic({user})")
        if token:
            modes.append("token")
        print(f"Auth: {' + '.join(modes) or 'REQUIRED'}")
    else:
        print("Auth: off (local)")
    print("Health: /healthz")
    print("Ctrl+C — остановить")
    if not args.no_open:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nstop")
        server.shutdown()


if __name__ == "__main__":
    main()
