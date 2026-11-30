"""Matchup engine checks. Run: python3 scripts/test_matchup_engine.py"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from matchup_engine import (  # noqa: E402
    WEIGHTS,
    label_for,
    score_from_inputs,
    weather_score,
)


def best(value=10, stat="yards"):
    return {"value": value, "pool": [value] + [value - 1] * 31, "higher_is_better": True, "stat": stat}


def worst(value=1, stat="yards"):
    return {"value": value, "pool": [value] + [value + 1] * 31, "higher_is_better": True, "stat": stat}


def middle(value=10, stat="yards"):
    pool = [value + 1] * 15 + [value] + [value - 1] * 16
    return {"value": value, "pool": pool, "higher_is_better": True, "stat": stat}


def defense(kind, stat="yards"):
    node = {"best": best, "worst": worst, "middle": middle}[kind]
    return {
        "def_yards": node(stat="yards" if stat == "yards" else stat),
        "def_attempts": node(stat="pass attempts"),
        "def_carries": node(stat="carries"),
        "def_targets": node(stat="targets"),
        "def_receptions": node(stat="receptions"),
        "def_completion": node(stat="completion rate"),
        "def_ypa": node(stat="yards per attempt"),
        "def_ypc": node(stat="yards per carry"),
        "def_ypt": node(stat="yards per target"),
        "def_explosive": node(stat="explosive plays"),
        "def_tds": node(stat="touchdowns"),
        "def_sack": {"value": 0.02 if kind == "best" else 0.12 if kind == "worst" else 0.06,
                     "pool": [0.12] * 31 + [0.02] if kind == "best" else [0.02] * 31 + [0.12] if kind == "worst" else [0.07] * 15 + [0.06] + [0.05] * 16,
                     "higher_is_better": False, "stat": "sack"},
        "def_hit": {"value": 0.05 if kind == "best" else 0.2 if kind == "worst" else 0.1,
                    "pool": [0.2] * 31 + [0.05] if kind == "best" else [0.05] * 31 + [0.2] if kind == "worst" else [0.12] * 15 + [0.1] + [0.08] * 16,
                    "higher_is_better": False, "stat": "quarterback-hit"},
        "def_rec_yards": node(stat="running back receiving yards"),
        "def_first": node(stat="first touchdowns"),
    }


def package(market, position, kind="best", **overrides):
    recent = {"best": (20, 10), "worst": (8, 16), "middle": (10, 10)}[kind]
    inputs = {
        "defense": defense(kind),
        "volume": {
            "attempts": defense(kind)["def_attempts"],
            "carries": defense(kind)["def_carries"],
            "targets": defense(kind)["def_targets"],
            "touches": defense(kind)["def_yards"],
            "first_rate": defense(kind)["def_first"],
            "snap": defense(kind)["def_yards"],
        },
        "recent": {"recent": recent[0], "season": recent[1], "games": 5},
        "team_rate": {"pass": defense(kind)["def_yards"], "rush": defense(kind)["def_yards"]},
        "vacated": {"best": 0.3, "worst": 0.0, "middle": 0.0}[kind],
        "protection": {"sack_rate": defense(kind)["def_sack"]},
        "front_score": {"best": 90, "worst": 15, "middle": 52}[kind],
        "total": defense(kind)["def_yards"],
        "implied": defense(kind)["def_yards"],
        "spread": {"best": 7 if market in ("pass_yds", "pass_tds", "rec_yds", "receptions") else -7,
                   "worst": -7 if market in ("pass_yds", "pass_tds", "rec_yds", "receptions") else 7,
                   "middle": 0}[kind],
        "weather": {"indoors": False, "wind": 5 if kind != "worst" else 24, "precip": 0 if kind != "worst" else 0.2, "chance": 10 if kind != "worst" else 80},
        "style": None if kind == "middle" else {
            "relevant": True,
            "games": 4,
            "season": 40,
            "bin": 70 if kind == "best" else 20,
        },
        "personnel": {
            "cb_known": True,
            "ol_known": True,
            "cb_out": kind == "best" and position in ("WR", "TE"),
            "cb_questionable": False,
            "ol_out": 2 if kind == "worst" and position in ("QB", "RB") else 0,
        },
        "prop_line": 64.5,
    }
    inputs.update(overrides)
    return score_from_inputs(market, position, inputs)


class MatchupEngineTest(unittest.TestCase):
    def test_labels(self):
        self.assertEqual(label_for(90), "Elite")
        self.assertEqual(label_for(75), "Strong")
        self.assertEqual(label_for(60), "Favorable")
        self.assertEqual(label_for(45), "Neutral")
        self.assertEqual(label_for(30), "Difficult")
        self.assertEqual(label_for(15), "Poor")
        self.assertEqual(label_for(0), "Very Poor")

    def test_existing_markets_only(self):
        self.assertNotIn("pass_att", WEIGHTS)
        for market, position in (
            ("pass_yds", "QB"),
            ("pass_tds", "QB"),
            ("rush_yds", "RB"),
            ("rush_att", "RB"),
            ("rec_yds", "WR"),
            ("receptions", "WR"),
            ("rec_yds", "TE"),
            ("anytime_td", "WR"),
            ("first_td", "RB"),
        ):
            result = package(market, position, "middle")
            self.assertIsNotNone(result["score"], market)
            self.assertIn(result["label"], {"Elite", "Strong", "Favorable", "Neutral", "Difficult", "Poor", "Very Poor"})

    def test_strong_neutral_poor(self):
        strong = package("rec_yds", "WR", "best")
        neutral = package("rec_yds", "WR", "middle")
        poor = package("rec_yds", "WR", "worst")
        self.assertGreaterEqual(strong["score"], 75)
        self.assertIn(strong["label"], {"Strong", "Elite"})
        self.assertTrue(45 <= neutral["score"] <= 74)
        self.assertLessEqual(poor["score"], 44)
        self.assertGreater(strong["score"], neutral["score"])
        self.assertGreater(neutral["score"], poor["score"])

    def test_market_specific_weights(self):
        yards = package("rec_yds", "WR", "best", defense={
            **defense("worst"),
            "def_yards": best(stat="receiving yards"),
            "def_ypt": best(stat="yards per target"),
        })
        catches = package("receptions", "WR", "best", defense={
            **defense("worst"),
            "def_yards": best(stat="receiving yards"),
            "def_ypt": best(stat="yards per target"),
        })
        self.assertGreater(yards["score"], catches["score"])

    def test_pass_volume_is_attempts_not_a_separate_prop(self):
        result = package("pass_yds", "QB", "best")
        texts = [reason["text"] for reason in result["reasons"]]
        self.assertTrue(any("pass attempts" in text for text in texts))

    def test_missing_data_is_not_zero(self):
        only_volume = score_from_inputs("pass_yds", "QB", {
            "volume": {"attempts": best(stat="pass attempts")},
            "prop_line": 250.5,
        })
        self.assertEqual(only_volume["score"], 100)
        self.assertIn("def_yards", only_volume["unavailable"])
        self.assertNotIn("def_yards", [reason["text"] for reason in only_volume["reasons"]])

    def test_prop_line_does_not_move_the_score(self):
        low = package("pass_yds", "QB", "middle", prop_line=199.5)
        high = package("pass_yds", "QB", "middle", prop_line=325.5)
        self.assertEqual(low["score"], high["score"])
        self.assertEqual(low["reasons"], high["reasons"])

    def test_injury_changes_the_score(self):
        healthy = package("rec_yds", "WR", "middle", vacated=0, personnel={
            "cb_known": True, "ol_known": True, "cb_out": False, "cb_questionable": False, "ol_out": 0,
        })
        vacated = package("rec_yds", "WR", "middle", vacated=0.28, personnel={
            "cb_known": True, "ol_known": True, "cb_out": False, "cb_questionable": False, "ol_out": 0,
        })
        corner = package("rec_yds", "WR", "middle", vacated=0, personnel={
            "cb_known": True, "ol_known": True, "cb_out": True, "cb_questionable": False, "ol_out": 0,
        })
        self.assertGreater(vacated["score"], healthy["score"])
        self.assertGreater(corner["score"], healthy["score"])
        self.assertTrue(any("corner" in reason["text"] for reason in corner["reasons"]))

    def test_weather_hits_passing_harder_than_rush_attempts(self):
        calm_pass = weather_score("pass_yds", {"indoors": False, "wind": 6, "precip": 0, "chance": 10})
        rough_pass = weather_score("pass_yds", {"indoors": False, "wind": 22, "precip": 0.1, "chance": 70})
        rough_rush = weather_score("rush_att", {"indoors": False, "wind": 22, "precip": 0.1, "chance": 70})
        self.assertEqual(calm_pass, 50)
        self.assertLess(rough_pass, rough_rush)
        self.assertIsNone(weather_score("pass_yds", {"indoors": True, "wind": 22, "precip": 0.2, "chance": 80}))
        indoors = package("pass_yds", "QB", "middle", weather={"indoors": True})
        self.assertIn("weather", indoors["unavailable"])

    def test_questionable_corner_is_smaller_than_out(self):
        out = package("receptions", "TE", "middle", personnel={
            "cb_known": True, "ol_known": False, "cb_out": True, "cb_questionable": False, "ol_out": 0,
        })
        questionable = package("receptions", "TE", "middle", personnel={
            "cb_known": True, "ol_known": False, "cb_out": False, "cb_questionable": True, "ol_out": 0,
        })
        self.assertGreater(out["score"], questionable["score"])
        self.assertTrue(any("questionable" in reason["text"] for reason in questionable["reasons"]))


if __name__ == "__main__":
    unittest.main()
