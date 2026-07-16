"""Geo filter: oblast must cancel city -100 penalty."""
from __future__ import annotations

import unittest

from filters.geo import apply_geo_filter, compute_geo_score


WEIGHTS = {
    "tatarsky_okrug": {"weight": 3.0, "toponyms": ["Татарск", "Татарский район"]},
    "novosibirsk_oblast_generic": {
        "weight": 1.2,
        "toponyms": ["Новосибирская область", "НСО"],
    },
    "novosibirsk_city": {
        "weight": -100,
        "toponyms": ["Новосибирск"],
        "exception_weight": 0.5,
        "exception_triggers": ["Татарск"],
    },
}


class GeoFixTests(unittest.TestCase):
    def test_oblast_and_city_not_killed(self):
        text = "В Новосибирске прошло совещание по Новосибирской области"
        score, matched = compute_geo_score(text, WEIGHTS)
        self.assertGreater(score, 0)
        self.assertIn("Новосибирская область", matched)

    def test_city_only_killed(self):
        text = "В Новосибирске ограбили магазин на Красном проспекте"
        score, _ = compute_geo_score(text, WEIGHTS)
        self.assertLessEqual(score, 0)

    def test_official_weak_geo_kept(self):
        class I:
            title = "Сводка МЧС"
            text = "Оперативная информация за сутки"
            source_type = "official"
            needs_review = False
            review_reason = None
            geo_score = 0
            matched_toponyms = []

        kept = apply_geo_filter([I()], WEIGHTS, drop_if_score_leq=0)
        self.assertEqual(len(kept), 1)
        self.assertTrue(kept[0].needs_review)


if __name__ == "__main__":
    unittest.main()
