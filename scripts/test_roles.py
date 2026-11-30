"""Starting-role checks. Run: python3 scripts/test_roles.py"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from build_board import assign_roles  # noqa: E402


class RoleTest(unittest.TestCase):
    def test_out_starter_moves_the_next_player_up(self):
        chart = [
            {"team": "DAL", "pos": "WR", "rank": "1", "gsis": "lamb"},
            {"team": "DAL", "pos": "WR", "rank": "2", "gsis": "pickens"},
            {"team": "DAL", "pos": "WR", "rank": "3", "gsis": "flournoy"},
            {"team": "MIN", "pos": "WR", "rank": "1", "gsis": "jefferson"},
            {"team": "MIN", "pos": "WR", "rank": "2", "gsis": "addison"},
            {"team": "MIN", "pos": "TE", "rank": "1", "gsis": "hockenson"},
            {"team": "MIN", "pos": "RB", "rank": "1", "gsis": "mason"},
            {"team": "MIN", "pos": "RB", "rank": "2", "gsis": "jones"},
        ]
        roles = assign_roles(chart, {"lamb", "addison"}, [("practice", "DAL", "WR", 4)])
        self.assertEqual(roles["pickens"], "WR1")
        self.assertEqual(roles["flournoy"], "WR2")
        self.assertEqual(roles["practice"], "WR3")
        self.assertNotIn("lamb", roles)
        self.assertEqual(roles["jefferson"], "WR1")
        self.assertNotIn("addison", roles)
        self.assertEqual(roles["hockenson"], "TE1")
        self.assertEqual(roles["mason"], "RB1")
        self.assertEqual(roles["jones"], "RB2")

    def test_questionable_player_keeps_the_chart_number(self):
        chart = [
            {"team": "DAL", "pos": "WR", "rank": "1", "gsis": "lamb"},
            {"team": "DAL", "pos": "WR", "rank": "2", "gsis": "pickens"},
        ]
        roles = assign_roles(chart, set(), [])
        self.assertEqual(roles["lamb"], "WR1")
        self.assertEqual(roles["pickens"], "WR2")


if __name__ == "__main__":
    unittest.main()
