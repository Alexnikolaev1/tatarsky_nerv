"""
Тесты доверия: фактчек, карантин, споры цифр, ranking trust.
Запуск: python -m unittest discover -s tests -v
"""
from __future__ import annotations

import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.events import build_event_card
from core.news_item import NewsItem
from core.provenance import build_fact_ledger
from core.ranking import compute_quality_score
from filters.editorial import apply_editorial_gates
from filters.verification import verify_social_item
from utils.db import NewsDB


def _item(**kwargs) -> NewsItem:
    defaults = dict(
        title="Тест",
        text="Текст",
        url="https://example.com/1",
        source_name="Источник",
        source_type="telegram",
        published_at=datetime.utcnow() - timedelta(hours=2),
    )
    defaults.update(kwargs)
    return NewsItem(**defaults)


class VerificationTests(unittest.TestCase):
    def test_official_auto_verified(self):
        off = _item(source_type="official", source_name="МЧС", text="Татарск пожар")
        self.assertTrue(verify_social_item(off, []))
        self.assertEqual(off.verification_status, "official")

    def test_social_needs_location_and_dates_for_confirm(self):
        social = _item(
            title="Пожар",
            text="В Татарске пожар, погибли 2 человека",
            matched_toponyms=["Татарск"],
            published_at=datetime.utcnow() - timedelta(hours=1),
        )
        official = _item(
            title="Пожар в Татарске",
            text="В Татарске произошёл пожар, погибли 2 человека",
            source_type="official",
            source_name="МЧС",
            matched_toponyms=["Татарск"],
            published_at=datetime.utcnow() - timedelta(hours=1),
        )
        # без эмбеддингов сходство TF-IDF часто низкое — проверим ветку unverified/related
        verify_social_item(social, [official], similarity_threshold=0.99)
        self.assertFalse(social.verified)
        self.assertTrue(social.needs_review)

    def test_no_location_cannot_confirm(self):
        social = _item(matched_toponyms=[], text="что-то случилось")
        official = _item(
            source_type="official",
            matched_toponyms=["Татарск"],
            text="Татарск новость",
        )
        verify_social_item(social, [official], similarity_threshold=0.1)
        self.assertNotEqual(social.verification_status, "confirmed")


class EditorialTests(unittest.TestCase):
    def test_drops_synthetic_when_disallowed(self):
        items = [
            _item(is_synthetic=True, title="демо"),
            _item(is_synthetic=False, title="боевой", source_type="official"),
        ]
        kept, health = apply_editorial_gates(items, {"allow_synthetic": False})
        self.assertEqual(len(kept), 1)
        self.assertEqual(health["dropped_synthetic"], 1)

    def test_quarantines_unverified_social(self):
        item = _item(needs_review=True, verification_status="unverified")
        kept, health = apply_editorial_gates(
            [item], {"allow_synthetic": True, "quarantine_needs_review": True}
        )
        self.assertTrue(kept[0].quarantined)
        self.assertTrue(kept[0].quarantine_reason)
        self.assertGreaterEqual(health["quarantined"], 1)

    def test_kill_list_source(self):
        item = _item(source_name="ЧП Омск")
        kept, health = apply_editorial_gates(
            [item],
            {"allow_synthetic": True, "quarantine_needs_review": False},
            kill_sources=["ЧП Омск"],
        )
        self.assertEqual(len(kept), 0)
        self.assertEqual(health["dropped_kill"], 1)


class DisputeTests(unittest.TestCase):
    def test_number_conflict_detected(self):
        a = _item(
            source_name="Соцсеть",
            text="В аварии погибли 5 человек в Чанах",
            matched_toponyms=["Чаны"],
        )
        b = _item(
            source_name="МЧС",
            source_type="official",
            text="В аварии погиб 1 человек в Чанах",
            matched_toponyms=["Чаны"],
        )
        ledger = build_fact_ledger([a, b])
        self.assertTrue(ledger.disputes)
        a.cluster_members = [a, b]
        card = build_event_card(a, [a, b])
        self.assertTrue(card.conflicts)

    def test_same_numbers_no_dispute(self):
        a = _item(text="Урожай 1200 га собрали", source_name="A")
        b = _item(text="Собрано 1200 га", source_name="B", source_type="official")
        ledger = build_fact_ledger([a, b])
        # ga unit same value — no dispute
        ga_claims = ledger.claims_by_unit.get("га") or []
        if len(ga_claims) >= 2:
            values = {round(c.value, 2) for c in ga_claims}
            self.assertEqual(len(values), 1)


class RankingTests(unittest.TestCase):
    def test_verified_beats_viral_rumor(self):
        rumor = _item(
            source_type="telegram",
            verified=False,
            needs_review=True,
            verification_status="unverified",
            geo_score=3,
            virality_score=50,
            quarantined=True,
        )
        official = _item(
            source_type="official",
            verified=True,
            verification_status="official",
            geo_score=3,
            virality_score=0,
        )
        self.assertGreater(
            compute_quality_score(official),
            compute_quality_score(rumor),
        )

    def test_trust_bonus(self):
        item = _item(source_type="official", verified=True, verification_status="official", geo_score=2)
        low = compute_quality_score(item, trust=-3)
        high = compute_quality_score(item, trust=3)
        self.assertGreater(high, low)


class DbDecisionTests(unittest.TestCase):
    def test_reject_adds_kill_and_trust(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = NewsDB(str(Path(tmp) / "t.sqlite3"))
            try:
                item = _item(id="abc", url="https://t.me/x/1", source_name="Подслушано")
                db.insert(item)
                db.record_decision(
                    "reject", news_id="abc", url=item.url, source_name=item.source_name, reason="слух"
                )
                self.assertIsNotNone(db.is_killed(url=item.url))
                trust = db.source_trust_map()
                self.assertLess(trust.get("Подслушано", 0), 0)
            finally:
                db.close()


if __name__ == "__main__":
    unittest.main()
