"""
tests/test_board_ux.py
Проверка, что live-доска содержит фильтры и хоткеи.
"""
from __future__ import annotations

import unittest
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from publisher.live_board import render_live_board_html


class BoardUxTests(unittest.TestCase):
    def test_live_board_has_workspace_features(self):
        html = render_live_board_html({
            "newspaper_name": "Тест",
            "run_date": "2026-07-14T12:00:00",
            "health": {"official_count": 1},
            "items": [{
                "id": "1",
                "headline": "Чаны: пожар",
                "summary": "Коротко",
                "url": "https://example.com",
                "source_name": "МЧС",
                "category": "ЧП",
                "quarantined": False,
                "verified": True,
                "needs_review": False,
                "is_official_bulletin": False,
                "fact_ledger": {},
            }, {
                "id": "2",
                "headline": "Слух",
                "summary": "Без подтверждения",
                "url": "https://t.me/x",
                "source_name": "TG",
                "category": "ЧП",
                "quarantined": True,
                "verified": False,
                "needs_review": True,
                "review_reason": "нет подтверждения",
                "is_official_bulletin": False,
                "fact_ledger": {"disputes": ["x"], "claims": {}},
            }],
            "events": [],
            "audit": [],
            "silent_sources": [],
        }, live=True)
        for needle in ("id=\"q\"", "setFilter", "keydown", "decideFocused", "Карантин", "Споры"):
            self.assertIn(needle, html)


if __name__ == "__main__":
    unittest.main()
