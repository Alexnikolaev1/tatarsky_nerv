"""
utils/db.py
SQLite: история новостей, решения редактора, kill-list, здоровье источников, trust.
"""
from __future__ import annotations

import json
import logging
import os
import sqlite3
from datetime import datetime, timedelta
from typing import Dict, List, Optional, Tuple

logger = logging.getLogger("tatarsky_nerv")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS news (
    id TEXT PRIMARY KEY,
    title TEXT,
    text TEXT,
    url TEXT,
    source_name TEXT,
    published_at TEXT,
    fetched_at TEXT,
    content_hash TEXT,
    embedding_json TEXT,
    category TEXT,
    quality_score REAL,
    cluster_id TEXT,
    verified INTEGER DEFAULT 0,
    verification_status TEXT,
    quarantined INTEGER DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_content_hash ON news(content_hash);
CREATE INDEX IF NOT EXISTS idx_published_at ON news(published_at);
CREATE INDEX IF NOT EXISTS idx_cluster_id ON news(cluster_id);

CREATE TABLE IF NOT EXISTS editorial_decisions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    news_id TEXT,
    url TEXT,
    source_name TEXT,
    decision TEXT NOT NULL,          -- publish | hold | reject
    reason TEXT,
    decided_at TEXT NOT NULL,
    run_date TEXT
);
CREATE INDEX IF NOT EXISTS idx_ed_url ON editorial_decisions(url);
CREATE INDEX IF NOT EXISTS idx_ed_source ON editorial_decisions(source_name);

CREATE TABLE IF NOT EXISTS kill_list (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT NOT NULL,              -- url | source | fingerprint
    value TEXT NOT NULL UNIQUE,
    reason TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS source_health (
    source_name TEXT PRIMARY KEY,
    last_ok_at TEXT,
    last_empty_at TEXT,
    last_error_at TEXT,
    last_error TEXT,
    last_count INTEGER DEFAULT 0,
    ok_streak INTEGER DEFAULT 0,
    fail_streak INTEGER DEFAULT 0
);

CREATE TABLE IF NOT EXISTS source_trust (
    source_name TEXT PRIMARY KEY,
    score REAL DEFAULT 0.0,          -- накопительный: publish +, reject -
    publish_count INTEGER DEFAULT 0,
    reject_count INTEGER DEFAULT 0,
    hold_count INTEGER DEFAULT 0,
    updated_at TEXT
);

CREATE TABLE IF NOT EXISTS run_metrics (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_date TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS audit_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    action TEXT NOT NULL,
    news_id TEXT,
    detail TEXT,
    actor TEXT,
    created_at TEXT NOT NULL
);
"""


class NewsDB:
    def __init__(self, db_path: str = "data/news_history.sqlite3"):
        os.makedirs(os.path.dirname(db_path) or ".", exist_ok=True)
        self.db_path = db_path
        self.conn = sqlite3.connect(db_path)
        self.conn.executescript(_SCHEMA)
        self._migrate()
        self.conn.commit()

    def _migrate(self) -> None:
        cols = {
            row[1]
            for row in self.conn.execute("PRAGMA table_info(news)").fetchall()
        }
        alterations = {
            "quality_score": "ALTER TABLE news ADD COLUMN quality_score REAL",
            "cluster_id": "ALTER TABLE news ADD COLUMN cluster_id TEXT",
            "verified": "ALTER TABLE news ADD COLUMN verified INTEGER DEFAULT 0",
            "verification_status": "ALTER TABLE news ADD COLUMN verification_status TEXT",
            "quarantined": "ALTER TABLE news ADD COLUMN quarantined INTEGER DEFAULT 0",
        }
        for col, sql in alterations.items():
            if col not in cols:
                self.conn.execute(sql)

    # --- news ---
    def exists_by_hash(self, content_hash: str) -> bool:
        cur = self.conn.execute(
            "SELECT 1 FROM news WHERE content_hash = ? LIMIT 1", (content_hash,)
        )
        return cur.fetchone() is not None

    def recent_embeddings(self, days: int = 30) -> List[Tuple[str, object]]:
        cutoff = (datetime.utcnow() - timedelta(days=days)).isoformat()
        cur = self.conn.execute(
            "SELECT id, embedding_json FROM news WHERE fetched_at >= ?", (cutoff,)
        )
        result = []
        for news_id, emb_json in cur.fetchall():
            if not emb_json:
                continue
            try:
                result.append((news_id, json.loads(emb_json)))
            except json.JSONDecodeError:
                continue
        return result

    def recent_official_proxies(self, days: int = 7) -> List:
        from types import SimpleNamespace

        cutoff = (datetime.utcnow() - timedelta(days=days)).isoformat()
        cur = self.conn.execute(
            """SELECT title, text, published_at, embedding_json, source_name, verified
               FROM news
               WHERE fetched_at >= ? AND verified = 1
               ORDER BY fetched_at DESC LIMIT 200""",
            (cutoff,),
        )
        proxies = []
        for title, text, published_at, emb_json, source_name, verified in cur.fetchall():
            if not emb_json:
                continue
            try:
                emb = json.loads(emb_json)
            except json.JSONDecodeError:
                continue
            pub = None
            if published_at:
                try:
                    pub = datetime.fromisoformat(published_at)
                except ValueError:
                    pub = None
            proxies.append(
                SimpleNamespace(
                    title=title or "",
                    text=text or "",
                    published_at=pub,
                    matched_toponyms=[],
                    source_name=source_name,
                    source_type="official",
                    _embedding=emb,
                )
            )
        return proxies

    def insert(self, news_item, embedding=None) -> None:
        emb_json = None
        if embedding is not None:
            try:
                emb_serializable = (
                    embedding.tolist() if hasattr(embedding, "tolist") else embedding
                )
                emb_json = json.dumps(emb_serializable, ensure_ascii=False)
            except Exception as exc:  # noqa: BLE001
                logger.warning("Не удалось сериализовать эмбеддинг: %s", exc)

        self.conn.execute(
            """INSERT OR REPLACE INTO news
               (id, title, text, url, source_name, published_at, fetched_at,
                content_hash, embedding_json, category, quality_score, cluster_id,
                verified, verification_status, quarantined)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                news_item.id,
                news_item.title,
                news_item.text,
                news_item.url,
                news_item.source_name,
                news_item.published_at.isoformat() if news_item.published_at else None,
                news_item.fetched_at.isoformat(),
                news_item.content_hash(),
                emb_json,
                news_item.category,
                getattr(news_item, "quality_score", None),
                getattr(news_item, "cluster_id", None),
                1 if getattr(news_item, "verified", False) else 0,
                getattr(news_item, "verification_status", None),
                1 if getattr(news_item, "quarantined", False) else 0,
            ),
        )
        self.conn.commit()

    def get_news(self, news_id: str) -> Optional[dict]:
        cur = self.conn.execute(
            "SELECT id, title, url, source_name, category, quarantined FROM news WHERE id = ?",
            (news_id,),
        )
        row = cur.fetchone()
        if not row:
            return None
        keys = ["id", "title", "url", "source_name", "category", "quarantined"]
        return dict(zip(keys, row))

    # --- editorial ---
    def record_decision(
        self,
        decision: str,
        news_id: Optional[str] = None,
        url: Optional[str] = None,
        source_name: Optional[str] = None,
        reason: str = "",
        run_date: Optional[str] = None,
    ) -> None:
        assert decision in ("publish", "hold", "reject")
        now = datetime.utcnow().isoformat()
        self.conn.execute(
            """INSERT INTO editorial_decisions
               (news_id, url, source_name, decision, reason, decided_at, run_date)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (news_id, url, source_name, decision, reason, now, run_date),
        )
        if source_name:
            self._apply_trust_delta(source_name, decision)
        if decision == "reject" and url:
            self.add_kill("url", url, reason or "editor reject")
        self.conn.commit()

    def _apply_trust_delta(self, source_name: str, decision: str) -> None:
        delta = {"publish": 1.0, "hold": 0.0, "reject": -1.5}.get(decision, 0.0)
        counts = {"publish_count": 0, "reject_count": 0, "hold_count": 0}
        counts[{
            "publish": "publish_count",
            "hold": "hold_count",
            "reject": "reject_count",
        }[decision]] = 1
        now = datetime.utcnow().isoformat()
        col = {
            "publish": "publish_count",
            "hold": "hold_count",
            "reject": "reject_count",
        }[decision]
        self.conn.execute(
            f"""INSERT INTO source_trust
                (source_name, score, publish_count, reject_count, hold_count, updated_at)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(source_name) DO UPDATE SET
                  score = score + ?,
                  {col} = {col} + 1,
                  updated_at = ?""",
            (
                source_name,
                delta,
                counts["publish_count"],
                counts["reject_count"],
                counts["hold_count"],
                now,
                delta,
                now,
            ),
        )

    def source_trust_map(self) -> Dict[str, float]:
        cur = self.conn.execute("SELECT source_name, score FROM source_trust")
        return {name: float(score or 0) for name, score in cur.fetchall()}

    def recent_decisions(self, limit: int = 50) -> List[dict]:
        cur = self.conn.execute(
            """SELECT news_id, url, source_name, decision, reason, decided_at
               FROM editorial_decisions ORDER BY id DESC LIMIT ?""",
            (limit,),
        )
        keys = ["news_id", "url", "source_name", "decision", "reason", "decided_at"]
        return [dict(zip(keys, row)) for row in cur.fetchall()]

    # --- kill list ---
    def add_kill(self, kind: str, value: str, reason: str = "") -> None:
        now = datetime.utcnow().isoformat()
        self.conn.execute(
            """INSERT OR IGNORE INTO kill_list (kind, value, reason, created_at)
               VALUES (?, ?, ?, ?)""",
            (kind, value.strip(), reason, now),
        )
        self.conn.commit()

    def is_killed(self, url: str = "", source_name: str = "", fingerprint: str = "") -> Optional[str]:
        checks = []
        if url:
            checks.append(("url", url))
        if source_name:
            checks.append(("source", source_name))
        if fingerprint:
            checks.append(("fingerprint", fingerprint))
        for kind, value in checks:
            cur = self.conn.execute(
                "SELECT reason FROM kill_list WHERE kind = ? AND value = ? LIMIT 1",
                (kind, value),
            )
            row = cur.fetchone()
            if row:
                return row[0] or f"kill:{kind}"
        return None

    def list_kills(self) -> List[dict]:
        cur = self.conn.execute(
            "SELECT kind, value, reason, created_at FROM kill_list ORDER BY id DESC"
        )
        return [
            {"kind": k, "value": v, "reason": r, "created_at": c}
            for k, v, r, c in cur.fetchall()
        ]

    # --- source health ---
    def record_source_result(
        self,
        source_name: str,
        status: str,
        count: int = 0,
        error: Optional[str] = None,
    ) -> None:
        now = datetime.utcnow().isoformat()
        cur = self.conn.execute(
            "SELECT ok_streak, fail_streak FROM source_health WHERE source_name = ?",
            (source_name,),
        )
        row = cur.fetchone()
        ok_s, fail_s = (row if row else (0, 0))
        if status == "ok":
            ok_s, fail_s = (ok_s or 0) + 1, 0
            self.conn.execute(
                """INSERT INTO source_health
                   (source_name, last_ok_at, last_count, ok_streak, fail_streak, last_error)
                   VALUES (?, ?, ?, ?, 0, NULL)
                   ON CONFLICT(source_name) DO UPDATE SET
                     last_ok_at=excluded.last_ok_at,
                     last_count=excluded.last_count,
                     ok_streak=excluded.ok_streak,
                     fail_streak=0,
                     last_error=NULL""",
                (source_name, now, count, ok_s),
            )
        elif status == "empty":
            fail_s = (fail_s or 0) + 1
            self.conn.execute(
                """INSERT INTO source_health
                   (source_name, last_empty_at, last_count, ok_streak, fail_streak)
                   VALUES (?, ?, 0, 0, ?)
                   ON CONFLICT(source_name) DO UPDATE SET
                     last_empty_at=excluded.last_empty_at,
                     last_count=0,
                     ok_streak=0,
                     fail_streak=excluded.fail_streak""",
                (source_name, now, fail_s),
            )
        else:  # error
            fail_s = (fail_s or 0) + 1
            self.conn.execute(
                """INSERT INTO source_health
                   (source_name, last_error_at, last_error, last_count, ok_streak, fail_streak)
                   VALUES (?, ?, ?, 0, 0, ?)
                   ON CONFLICT(source_name) DO UPDATE SET
                     last_error_at=excluded.last_error_at,
                     last_error=excluded.last_error,
                     last_count=0,
                     ok_streak=0,
                     fail_streak=excluded.fail_streak""",
                (source_name, now, (error or "")[:500], fail_s),
            )
        self.conn.commit()

    def silent_sources(self, hours: int = 36) -> List[dict]:
        """Источники без успешного сбора дольше `hours` (или с fail_streak>=3)."""
        cutoff = (datetime.utcnow() - timedelta(hours=hours)).isoformat()
        cur = self.conn.execute(
            """SELECT source_name, last_ok_at, last_empty_at, last_error_at,
                      last_error, fail_streak, last_count
               FROM source_health"""
        )
        silent = []
        for name, ok, empty, err_at, err, fail, cnt in cur.fetchall():
            stale = (not ok) or (ok < cutoff)
            if stale or (fail or 0) >= 3:
                silent.append({
                    "source_name": name,
                    "last_ok_at": ok,
                    "last_empty_at": empty,
                    "last_error_at": err_at,
                    "last_error": err,
                    "fail_streak": fail or 0,
                    "last_count": cnt or 0,
                })
        return silent

    def save_run_metrics(self, run_date: str, payload: dict) -> None:
        self.conn.execute(
            "INSERT INTO run_metrics (run_date, payload_json, created_at) VALUES (?, ?, ?)",
            (run_date, json.dumps(payload, ensure_ascii=False), datetime.utcnow().isoformat()),
        )
        self.conn.commit()

    def record_audit(
        self,
        action: str,
        news_id: Optional[str] = None,
        detail: str = "",
        actor: str = "system",
    ) -> None:
        self.conn.execute(
            """INSERT INTO audit_log (action, news_id, detail, actor, created_at)
               VALUES (?, ?, ?, ?, ?)""",
            (action, news_id, detail, actor, datetime.utcnow().isoformat()),
        )
        self.conn.commit()

    def recent_audit(self, limit: int = 50) -> List[dict]:
        cur = self.conn.execute(
            """SELECT action, news_id, detail, actor, created_at
               FROM audit_log ORDER BY id DESC LIMIT ?""",
            (limit,),
        )
        keys = ["action", "news_id", "detail", "actor", "created_at"]
        return [dict(zip(keys, row)) for row in cur.fetchall()]

    def weekly_metrics(self, days: int = 7) -> List[dict]:
        cutoff = (datetime.utcnow() - timedelta(days=days)).isoformat()
        cur = self.conn.execute(
            "SELECT run_date, payload_json, created_at FROM run_metrics WHERE created_at >= ? ORDER BY id",
            (cutoff,),
        )
        out = []
        for run_date, payload, created in cur.fetchall():
            try:
                data = json.loads(payload)
            except json.JSONDecodeError:
                data = {}
            data["run_date"] = run_date
            data["created_at"] = created
            out.append(data)
        return out

    def close(self):
        self.conn.close()
