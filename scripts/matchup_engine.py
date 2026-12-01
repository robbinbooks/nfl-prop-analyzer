"""Market-specific matchup score for the NBA Prop Analyzer.

A score of 100 is the most favorable opponent and game situation for that
prop. It is not the chance the player clears the sportsbook line. The prop
line is ignored. Weights are a starting point and are meant to be changed
after a historical check. They are not a validated model.

Factors that are missing are left out and the remaining weights are rescaled.
A missing factor is never stored as zero.
"""

from __future__ import annotations

OMITTED = [
    "Individual defender assignment",
    "On/off lineup net rating",
    "Shot-profile vs opponent scheme",
    "Minutes projection model",
    "Back-to-back rest adjustment (full)",
]

WEIGHTS = {
    "pts": {
        "def_points": 22, "pace": 12, "volume": 16, "recent": 14,
        "home": 4, "vacated": 8, "team_offense": 8, "implied": 6, "total": 4,
    },
    "reb": {
        "def_rebounds": 24, "pace": 8, "volume": 18, "recent": 14,
        "home": 4, "vacated": 10, "team_offense": 6, "total": 4,
    },
    "ast": {
        "def_assists": 22, "pace": 10, "volume": 18, "recent": 14,
        "home": 4, "vacated": 10, "team_offense": 8, "total": 4,
    },
    "fg3m": {
        "def_threes": 24, "pace": 8, "volume": 18, "recent": 14,
        "home": 4, "vacated": 8, "team_offense": 8, "total": 4,
    },
    "stl": {
        "def_turnovers": 18, "pace": 8, "volume": 20, "recent": 16,
        "home": 4, "vacated": 8, "team_offense": 6,
    },
    "blk": {
        "def_blocks_allowed": 20, "pace": 6, "volume": 20, "recent": 16,
        "home": 4, "vacated": 10, "team_offense": 6,
    },
    "pra": {
        "def_points": 14, "def_rebounds": 10, "def_assists": 10, "pace": 10,
        "volume": 16, "recent": 14, "home": 4, "vacated": 8, "team_offense": 6, "total": 4,
    },
    "pr": {
        "def_points": 16, "def_rebounds": 14, "pace": 10, "volume": 16,
        "recent": 14, "home": 4, "vacated": 8, "team_offense": 6, "total": 4,
    },
    "pa": {
        "def_points": 16, "def_assists": 14, "pace": 10, "volume": 16,
        "recent": 14, "home": 4, "vacated": 8, "team_offense": 6, "total": 4,
    },
    "ra": {
        "def_rebounds": 16, "def_assists": 16, "pace": 8, "volume": 16,
        "recent": 14, "home": 4, "vacated": 10, "team_offense": 6, "total": 4,
    },
}

LABELS = [
    (90, "Elite"),
    (75, "Strong"),
    (60, "Favorable"),
    (45, "Neutral"),
    (30, "Difficult"),
    (15, "Poor"),
    (0, "Very Poor"),
]

REASON_TEXT = {
    "def_points": ("Opponent allows above-average points", "Opponent allows fewer points than most"),
    "def_rebounds": ("Opponent allows above-average rebounds", "Opponent allows fewer rebounds than most"),
    "def_assists": ("Opponent allows above-average assists", "Opponent allows fewer assists than most"),
    "def_threes": ("Opponent allows above-average threes", "Opponent allows fewer threes than most"),
    "def_turnovers": ("Opponent turns it over more than most", "Opponent protects the ball"),
    "def_blocks_allowed": ("Opponent allows more blocks than most", "Opponent finishes inside cleanly"),
    "pace": ("Higher-scoring environment", "Slower scoring environment"),
    "volume": ("Strong season volume for this prop", "Low season volume for this prop"),
    "recent": ("Recent form is hot for this prop", "Recent form is cold for this prop"),
    "home": ("Home spot", "Road spot"),
    "vacated": ("Teammates who are out leave extra opportunity", "Full rotation ahead of him"),
    "team_offense": ("Team scores at a high rate", "Team scores at a low rate"),
    "implied": ("Game script leans toward usage", "Game script may limit usage"),
    "total": ("Elevated game total environment", "Lower game total environment"),
}


def clamp(value: float, low: float = 0.0, high: float = 100.0) -> float:
    return max(low, min(high, value))


def label_for(score: int) -> str:
    for floor, label in LABELS:
        if score >= floor:
            return label
    return "Very Poor"


def percentile_score(value: float | None, values: list[float], higher_better: bool) -> float | None:
    if value is None or not values:
        return None
    ordered = sorted(values)
    if len(ordered) == 1:
        return 50.0
    # Rank among peers: higher_better means larger raw value → higher score.
    below = sum(1 for item in ordered if item < value)
    equal = sum(1 for item in ordered if item == value)
    pct = (below + 0.5 * equal) / len(ordered)
    if not higher_better:
        pct = 1.0 - pct
    return round(100 * pct, 1)


def reason(factor: str, score: float | None) -> dict | None:
    if score is None:
        return None
    up, down = REASON_TEXT.get(factor, ("Helps this prop", "Hurts this prop"))
    if score >= 58:
        return {"tone": "up", "text": up}
    if score <= 42:
        return {"tone": "down", "text": down}
    return None


def matchup_for(context: dict, market_id: str, player: dict, opponent: str) -> dict:
    weights = WEIGHTS.get(market_id) or WEIGHTS["pts"]
    team_stats = context["teams"]
    opp = team_stats.get(opponent) or {}
    league = context["league"]

    factors: dict[str, float | None] = {
        "def_points": percentile_score(opp.get("papg"), league["papg"], True),
        "def_rebounds": percentile_score(opp.get("rpg_allowed"), league["rpg_allowed"], True),
        "def_assists": percentile_score(opp.get("apg_allowed"), league["apg_allowed"], True),
        "def_threes": percentile_score(opp.get("tpg_allowed"), league["tpg_allowed"], True),
        "def_turnovers": percentile_score(opp.get("tov"), league["tov"], True),
        "def_blocks_allowed": percentile_score(opp.get("bpg_allowed"), league["bpg_allowed"], True),
        "pace": percentile_score(opp.get("pace"), league["pace"], True),
        "volume": percentile_score(player.get("volume"), league["volume"].get(market_id, []), True),
        "recent": percentile_score(player.get("recent"), league["recent"].get(market_id, []), True),
        "home": 58.0 if player.get("home") else 42.0,
        "vacated": percentile_score(player.get("vacated"), [0, 1, 2, 3, 4], True),
        "team_offense": percentile_score((team_stats.get(player.get("team")) or {}).get("ppg"), league["ppg"], True),
        "implied": player.get("implied"),
        "total": player.get("total_env"),
    }

    used = []
    unavailable = []
    score_sum = 0.0
    weight_sum = 0.0
    reasons = []
    for key, weight in weights.items():
        value = factors.get(key)
        if value is None:
            unavailable.append(key)
            continue
        used.append(key)
        score_sum += weight * float(value)
        weight_sum += weight
        tip = reason(key, float(value))
        if tip:
            reasons.append(tip)

    score = int(round(score_sum / weight_sum)) if weight_sum else 50
    score = int(clamp(score))
    label = label_for(score)
    summary = f"{label} matchup for this prop."
    return {
        "score": score,
        "label": label,
        "summary": summary,
        "reasons": reasons[:8],
        "unavailable": unavailable,
        "blurb": summary,
    }
