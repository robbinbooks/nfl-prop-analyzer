"""Market-specific matchup score for the Prop Analyzer.

A score of 100 is the most favorable opponent and game situation for that
prop. It is not the chance the player clears the sportsbook line. The prop
line is ignored. Weights are a starting point and are meant to be changed
after a historical check. They are not a validated model.

Factors that are missing are left out and the remaining weights are rescaled.
A missing factor is never stored as zero.

These inputs are not in the files we have, so they are never estimated:
man/zone coverage, hurry/pressure rate, route participation, offensive-line
grades, and a receiver-versus-corner assignment. Sack rate and quarterback-hit
rate are used under those names. Snap share stands in for route participation.
"""

from __future__ import annotations

import csv
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "raw"

# Unvalidated. Edit these to change the mix. Each market rescales to the
# factors that actually have a value.
WEIGHTS = {
    "pass_yds": {
        "def_yards": 14, "def_attempts": 8, "def_completion": 5, "def_ypa": 8,
        "def_explosive": 5, "def_sack": 7, "def_hit": 5, "volume": 10,
        "snap": 4, "recent": 8, "team_rate": 5, "vacated": 4, "protection": 6,
        "total": 4, "implied": 3, "script": 4, "weather": 4, "style": 6, "personnel": 4,
    },
    "pass_tds": {
        "def_tds": 18, "def_yards": 8, "def_explosive": 8, "def_sack": 6,
        "def_hit": 4, "volume": 10, "snap": 4, "recent": 8, "team_rate": 5,
        "vacated": 4, "protection": 5, "total": 5, "implied": 6, "script": 3,
        "weather": 3, "style": 3, "personnel": 4,
    },
    "rush_yds": {
        "def_yards": 16, "def_carries": 8, "def_ypc": 10, "def_explosive": 8,
        "def_rec_yards": 4, "volume": 12, "snap": 4, "recent": 8, "team_rate": 6,
        "vacated": 6, "front_ypc": 6, "total": 3, "implied": 3, "script": 6,
        "weather": 2, "style": 4, "personnel": 4,
    },
    "rush_att": {
        "def_carries": 16, "def_yards": 6, "volume": 16, "snap": 6, "recent": 10,
        "team_rate": 10, "vacated": 10, "front_ypc": 4, "total": 3, "implied": 3,
        "script": 10, "weather": 2, "personnel": 4,
    },
    "rec_yds": {
        "def_yards": 16, "def_targets": 10, "def_receptions": 6, "def_ypt": 10,
        "def_explosive": 8, "def_tds": 4, "volume": 12, "snap": 5, "recent": 8,
        "team_rate": 5, "vacated": 6, "total": 3, "implied": 3, "script": 4,
        "weather": 4, "style": 4, "personnel": 14,
    },
    "receptions": {
        "def_targets": 16, "def_receptions": 16, "def_completion": 8, "def_yards": 6,
        "volume": 14, "snap": 6, "recent": 8, "team_rate": 6, "vacated": 8,
        "total": 3, "implied": 3,         "script": 4, "weather": 2, "personnel": 14,
    },
    "anytime_td": {
        "def_tds": 22, "def_explosive": 8, "volume": 14, "snap": 6, "recent": 10,
        "vacated": 8, "total": 6, "implied": 10, "team_rate": 4, "weather": 4,
        "personnel": 8,
    },
    "first_td": {
        "def_first": 28, "volume": 18, "recent": 12, "vacated": 8, "total": 8,
        "implied": 12, "team_rate": 6, "personnel": 8,
    },
}

WEATHER_SENSITIVITY = {
    "pass_yds": 1.0,
    "pass_tds": 0.7,
    "rec_yds": 0.75,
    "receptions": 0.45,
    "rush_yds": 0.25,
    "rush_att": 0.15,
    "anytime_td": 0.4,
    "first_td": 0.3,
}

SCRIPT = {
    "pass_yds": "pass",
    "pass_tds": "pass",
    "rec_yds": "pass",
    "receptions": "pass",
    "rush_yds": "rush",
    "rush_att": "rush",
    "anytime_td": "neutral",
    "first_td": "neutral",
}

VOLUME_KEY = {
    "pass_yds": "attempts",
    "pass_tds": "attempts",
    "rush_yds": "carries",
    "rush_att": "carries",
    "rec_yds": "targets",
    "receptions": "targets",
    "anytime_td": "touches",
    "first_td": "first_rate",
}

TEAM_RATE_KEY = {
    "pass_yds": "pass",
    "pass_tds": "pass",
    "rec_yds": "pass",
    "receptions": "pass",
    "rush_yds": "rush",
    "rush_att": "rush",
    "anytime_td": "pass",
    "first_td": "pass",
}

# Points added when a starting corner is out or questionable. Not a coverage grade.
CB_OUT_BUMP = 25
CB_QUESTIONABLE_BUMP = 12
OL_OUT_PENALTY = 6
CHANGE_SCALE = 50
SCRIPT_PER_POINT = 2
WIND_START = 12
WIND_STEP = 2.0

OMITTED = [
    "Man/zone coverage",
    "Pressure rate",
    "Route participation",
    "Offensive-line grades",
    "Receiver versus corner",
    "Home/away split",
]

STAT_NAME = {
    "def_yards": "yards",
    "def_attempts": "pass attempts",
    "def_carries": "carries",
    "def_targets": "targets",
    "def_receptions": "receptions",
    "def_completion": "completions",
    "def_ypa": "yards per attempt",
    "def_ypc": "yards per carry",
    "def_ypt": "yards per target",
    "def_explosive": "explosive plays",
    "def_tds": "touchdowns",
    "def_sack": "sacks",
    "def_hit": "quarterback hits",
    "def_rec_yards": "running back receiving yards",
    "def_first": "first touchdowns",
}


def clamp(score: float) -> int:
    return max(0, min(100, int(round(score))))


def label_for(score: int) -> str:
    if score >= 90:
        return "Elite"
    if score >= 75:
        return "Strong"
    if score >= 60:
        return "Favorable"
    if score >= 45:
        return "Neutral"
    if score >= 30:
        return "Difficult"
    if score >= 15:
        return "Poor"
    return "Very Poor"


def rank_score(value, population, higher_is_better: bool = True):
    """0–100 from a rank inside a real distribution. 100 is the favorable end."""
    if value is None:
        return None
    pool = [float(item) for item in population if item is not None]
    if len(pool) < 2:
        return None
    number = float(value)
    better = 0
    for other in pool:
        if higher_is_better and other > number:
            better += 1
        elif not higher_is_better and other < number:
            better += 1
    place = better + 1
    return clamp(100 * (len(pool) - place) / (len(pool) - 1))


def change_score(recent, season, games):
    if recent is None or season is None or games is None or games < 3:
        return None
    if season <= 0:
        return None
    return clamp(50 + ((recent / season) - 1) * CHANGE_SCALE)


def weather_score(market_id: str, weather: dict | None):
    if not weather or weather.get("indoors"):
        return None
    wind = weather.get("wind")
    precip = weather.get("precip")
    chance = weather.get("chance")
    if wind is None and precip is None and chance is None:
        return None
    penalty = 0.0
    if wind is not None:
        penalty += max(0.0, float(wind) - WIND_START) * WIND_STEP
    if chance is not None and float(chance) >= 40:
        penalty += (float(chance) - 40) * 0.25
    if precip is not None and float(precip) >= 0.05:
        penalty += 10
    if penalty == 0:
        return 50
    return clamp(50 - penalty * WEATHER_SENSITIVITY[market_id])


def script_score(market_id: str, spread):
    if spread is None or SCRIPT[market_id] == "neutral":
        return None
    direction = 1 if SCRIPT[market_id] == "pass" else -1
    return clamp(50 + direction * float(spread) * SCRIPT_PER_POINT)


def style_score(style: dict | None):
    if not style or not style.get("relevant"):
        return None
    if style.get("games", 0) < 3:
        return None
    season = style.get("season")
    faced = style.get("bin")
    if season is None or faced is None or season <= 0:
        return None
    return clamp(50 + ((faced - season) / season) * 40)


def personnel_score(market_id: str, position: str, info: dict | None):
    if not info:
        return None
    catching = market_id in ("rec_yds", "receptions") or (
        market_id in ("anytime_td", "first_td") and position in ("WR", "TE")
    )
    blocking = market_id in ("pass_yds", "pass_tds", "rush_yds", "rush_att") or (
        market_id in ("anytime_td", "first_td") and position in ("QB", "RB", "FB")
    )
    if catching:
        if not info.get("cb_known"):
            return None
        if info.get("cb_out"):
            return clamp(50 + CB_OUT_BUMP)
        if info.get("cb_questionable"):
            return clamp(50 + CB_QUESTIONABLE_BUMP)
        return 50
    if blocking:
        if not info.get("ol_known"):
            return None
        return clamp(50 - OL_OUT_PENALTY * int(info.get("ol_out") or 0))
    return None


def _rated(node):
    if not node or node.get("value") is None:
        return None
    return rank_score(node["value"], node.get("pool") or [], node.get("higher_is_better", True))


def _phrase(score, high: str, low: str):
    if score is None:
        return None
    if score >= 60:
        return high
    if score <= 40:
        return low
    return None


def defense_phrase(score: int, stat: str, inverted: bool = False):
    if inverted:
        high = f"Opponent {stat} rate is lower than most"
        low = f"Opponent {stat} rate is higher than most"
    else:
        high = f"Opponent allows above-average {stat}"
        low = f"Opponent allows fewer {stat} than most"
    return _phrase(score, high, low)


def factor_scores(market_id: str, position: str, inputs: dict) -> list[dict]:
    """Return every weighted factor. score is None when that input is absent."""
    weights = WEIGHTS[market_id]
    defense = inputs.get("defense") or {}
    out = []

    def add(key: str, score, text):
        if key not in weights:
            return
        out.append({
            "id": key,
            "score": score,
            "weight": weights[key],
            "text": text if score is not None else None,
        })

    for key in list(weights):
        if not key.startswith("def_"):
            continue
        node = defense.get(key)
        inverted = bool(node and node.get("higher_is_better") is False)
        score = _rated(node)
        stat = (node or {}).get("stat") or STAT_NAME.get(key, key)
        add(key, score, defense_phrase(score, stat, inverted) if score is not None else None)

    volume_node = (inputs.get("volume") or {}).get(VOLUME_KEY[market_id])
    volume = _rated(volume_node)
    volume_name = {
        "attempts": "pass attempts",
        "carries": "carries",
        "targets": "targets",
        "touches": "touches",
        "first_rate": "first-touchdown rate",
    }[VOLUME_KEY[market_id]]
    add("volume", volume, _phrase(
        volume,
        f"High expected {volume_name}",
        f"Low expected {volume_name}",
    ))

    snap = _rated((inputs.get("volume") or {}).get("snap"))
    add("snap", snap, _phrase(snap, "High snap share", "Low snap share"))

    recent_node = inputs.get("recent") or {}
    recent = change_score(recent_node.get("recent"), recent_node.get("season"), recent_node.get("games"))
    recent_word = "up" if recent is not None and recent >= 60 else "down"
    add("recent", recent, None if recent is None or 40 < recent < 60 else f"Usage is {recent_word} over the last 5 games")

    team_node = (inputs.get("team_rate") or {}).get(TEAM_RATE_KEY[market_id])
    team = _rated(team_node)
    tendency = "pass" if TEAM_RATE_KEY[market_id] == "pass" else "rush"
    add("team_rate", team, _phrase(
        team,
        f"Team {tendency}es more often than most",
        f"Team {tendency}es less often than most",
    ))

    vacated = inputs.get("vacated")
    vacated_score = None if vacated is None else clamp(50 + min(float(vacated), 0.45) * 100)
    add("vacated", vacated_score, _phrase(
        vacated_score,
        "Teammates who are out leave extra opportunity",
        "Little vacated opportunity",
    ))

    protection = _rated((inputs.get("protection") or {}).get("sack_rate"))
    add("protection", protection, _phrase(
        protection,
        "Offensive line has allowed a low sack rate",
        "Offensive line has allowed a high sack rate",
    ))

    front = inputs.get("front_score")
    if front is None:
        front = _rated(inputs.get("front_ypc"))
    add("front_ypc", front, _phrase(
        front,
        "Run environment is favorable",
        "Run environment is difficult",
    ))

    total = _rated(inputs.get("total"))
    add("total", total, _phrase(total, "High game total", "Low game total"))
    implied = _rated(inputs.get("implied"))
    add("implied", implied, _phrase(
        implied,
        "Team implied total is above most games",
        "Team implied total is below most games",
    ))

    script = script_score(market_id, inputs.get("spread"))
    if SCRIPT[market_id] == "pass":
        script_text = _phrase(script, "Pass-friendly game script", "Run-friendly game script")
    else:
        script_text = _phrase(script, "Run-friendly game script", "Pass-friendly game script")
    add("script", script, script_text)

    weather = weather_score(market_id, inputs.get("weather"))
    add("weather", weather, _phrase(
        weather,
        "Weather is not a problem",
        "Wind or rain works against this prop",
    ))

    style = style_score(inputs.get("style"))
    add("style", style, _phrase(
        style,
        "Production has held up against this defensive style",
        "Production has dipped against this defensive style",
    ))

    people = personnel_score(market_id, position, inputs.get("personnel"))
    if people is None:
        people_text = None
    elif people >= 60 and (inputs.get("personnel") or {}).get("cb_questionable") and not (inputs.get("personnel") or {}).get("cb_out"):
        people_text = "Opposing starting corner is questionable"
    elif people >= 60:
        people_text = "Opposing starting corner is out"
    elif people <= 40:
        people_text = "Offensive linemen are out"
    else:
        people_text = None
    add("personnel", people, people_text)
    return out


def score_from_inputs(market_id: str, position: str, inputs: dict) -> dict:
    """Combine the available factors. `prop_line` may be present and is not read."""
    factors = factor_scores(market_id, position, inputs)
    available = [factor for factor in factors if factor["score"] is not None]
    unavailable = [factor["id"] for factor in factors if factor["score"] is None]
    if not available:
        return {
            "score": None,
            "label": "Unavailable",
            "reasons": [],
            "unavailable": unavailable,
            "summary": "Matchup inputs are not available for this prop.",
        }
    weight = sum(factor["weight"] for factor in available)
    score = clamp(sum(factor["score"] * factor["weight"] for factor in available) / weight)
    ranked = sorted(
        [factor for factor in available if factor["text"]],
        key=lambda factor: abs(factor["score"] - 50) * factor["weight"],
        reverse=True,
    )
    reasons = []
    ups = [factor for factor in ranked if factor["score"] >= 60]
    downs = [factor for factor in ranked if factor["score"] <= 40]
    for factor in ups[:4] + downs[:3]:
        reasons.append({"tone": "up" if factor["score"] >= 60 else "down", "text": factor["text"]})
    label = label_for(score)
    return {
        "score": score,
        "label": label,
        "reasons": reasons,
        "unavailable": unavailable,
        "summary": f"{label} matchup for this prop.",
    }


def num(row: dict, key: str) -> float:
    raw = row.get(key) or 0
    try:
        return float(raw)
    except (TypeError, ValueError):
        return 0.0


def canon_team(code: str) -> str:
    return {"LAR": "LA", "WSH": "WAS"}.get(code or "", code or "")


def _mean(values: list[float]):
    if not values:
        return None
    return sum(values) / len(values)


def _last(values: list[float], count: int):
    if len(values) < 3:
        return None
    return _mean(values[-count:])


def load_environment(path: Path | None = None) -> dict:
    """Spread, total, implied points, and weather keyed by team abbreviation."""
    slate_path = path or (ROOT / "web" / "data" / "slate.json")
    if not slate_path.exists():
        return {}
    import json
    slate = json.loads(slate_path.read_text())
    found = {}
    for game in slate.get("games") or []:
        total = (game.get("total") or {}).get("line")
        weather = game.get("weather") or {}
        indoors = bool(game.get("indoors"))
        for side in ("away", "home"):
            team = canon_team(((game.get(side) or {}).get("abbr")) or "")
            if not team:
                continue
            spread = ((game.get(f"{side}Market") or {}).get("spread") or {}).get("draftkings")
            implied = None
            if total is not None and spread is not None:
                implied = (float(total) - float(spread)) / 2
            found[team] = {
                "total": None if total is None else float(total),
                "spread": None if spread is None else float(spread),
                "implied": implied,
                "indoors": indoors,
                "wind": None if indoors else weather.get("windMph"),
                "precip": None if indoors else weather.get("precipIn"),
                "chance": None if indoors else weather.get("precipChance"),
            }
    return found


def load_injuries(week: int, path: Path | None = None) -> list[dict]:
    injury_path = path or (RAW / "injuries_2026.csv")
    if not injury_path.exists():
        return []
    rows = []
    with injury_path.open(newline="") as handle:
        for row in csv.DictReader(handle):
            if row.get("season_type") not in ("", "REG"):
                continue
            if row.get("week") != str(week):
                continue
            status = (row.get("report_status") or "").strip().lower()
            if status not in ("out", "doubtful", "questionable"):
                continue
            if not row.get("gsis_id"):
                continue
            rows.append({
                "id": row["gsis_id"],
                "team": canon_team(row.get("team") or ""),
                "position": row.get("position") or "",
                "status": status,
                "name": row.get("full_name") or "",
            })
    return rows


def load_blitz(current_week: int) -> dict[tuple[str, int], float]:
    """Blitz rate faced from each defense in each past week. Empty when charting is absent."""
    ftn_path = RAW / "ftn_charting_2026.csv"
    pbp_path = RAW / "play_by_play_2026.csv"
    if not ftn_path.exists():
        RAW.mkdir(parents=True, exist_ok=True)
        import subprocess
        result = subprocess.run(
            ["curl", "-fsSL", "-o", str(ftn_path),
             "https://github.com/nflverse/nflverse-data/releases/download/ftn_charting/ftn_charting_2026.csv"],
            capture_output=True, text=True, timeout=90, check=False,
        )
        if result.returncode != 0:
            print("charting download skipped")
            ftn_path.unlink(missing_ok=True)
    if not ftn_path.exists() or not pbp_path.exists():
        return {}
    passes: dict[tuple[str, int], str] = {}
    with pbp_path.open(newline="") as handle:
        reader = csv.reader(handle)
        header = next(reader)
        index = {name: i for i, name in enumerate(header)}

        def column(row, name):
            slot = index.get(name)
            if slot is None or slot >= len(row):
                return ""
            return row[slot]

        for row in reader:
            if column(row, "season_type") not in ("", "REG"):
                continue
            if column(row, "pass_attempt") not in ("1", "1.0"):
                continue
            try:
                week = int(float(column(row, "week") or 0))
                play_id = int(float(column(row, "play_id") or 0))
            except ValueError:
                continue
            if week >= current_week or week < 1:
                continue
            defense = canon_team(column(row, "defteam"))
            if defense:
                passes[(column(row, "game_id"), play_id)] = defense
    totals: dict[tuple[str, int], list[int]] = defaultdict(lambda: [0, 0])
    with ftn_path.open(newline="") as handle:
        for row in csv.DictReader(handle):
            try:
                week = int(float(row.get("week") or 0))
                play_id = int(float(row.get("nflverse_play_id") or 0))
            except ValueError:
                continue
            if week >= current_week:
                continue
            defense = passes.get((row.get("nflverse_game_id") or "", play_id))
            if not defense:
                continue
            bucket = totals[(defense, week)]
            bucket[0] += 1
            blitzers = row.get("n_blitzers") or ""
            try:
                if float(blitzers) > 0:
                    bucket[1] += 1
            except ValueError:
                continue
    return {
        key: hits / plays
        for key, (plays, hits) in totals.items()
        if plays
    }


def _snap_index(roster: list[dict], current_week: int):
    pfr_to_gsis = {}
    name_team = {}
    for row in roster:
        if row.get("pfr_id") and row.get("gsis_id"):
            pfr_to_gsis[row["pfr_id"]] = row["gsis_id"]
        if row.get("full_name") and row.get("gsis_id") and row.get("team"):
            name_team[(row["full_name"].lower(), canon_team(row["team"]))] = row["gsis_id"]
    offense: dict[tuple[str, int], float] = {}
    defense_snaps: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))
    positions: dict[str, str] = {}
    snap_path = RAW / "snap_counts_2026.csv"
    if not snap_path.exists():
        return offense, defense_snaps, positions
    with snap_path.open(newline="") as handle:
        for snap in csv.DictReader(handle):
            if snap.get("game_type") not in ("", "REG"):
                continue
            try:
                week = int(snap["week"])
            except (TypeError, ValueError):
                continue
            if week >= current_week:
                continue
            team = canon_team(snap.get("team") or "")
            gsis = pfr_to_gsis.get(snap.get("pfr_player_id") or "")
            if not gsis:
                gsis = name_team.get(((snap.get("player") or "").lower(), team))
            if not gsis:
                continue
            position = snap.get("position") or ""
            positions[gsis] = position
            if num(snap, "offense_snaps") > 0:
                offense[(gsis, week)] = num(snap, "offense_pct")
            if position == "CB" and num(snap, "defense_snaps") > 0:
                defense_snaps[team][gsis] += num(snap, "defense_snaps")
            if position in {"T", "G", "C", "OT", "OG", "OL"} and num(snap, "offense_snaps") > 0:
                defense_snaps[f"ol:{team}"][gsis] += num(snap, "offense_snaps")
    return offense, defense_snaps, positions


def build_context(stats, roster, games_played, current_week, first_allowed, environment, injuries, blitz, injuries_known: bool = True) -> dict:
    offense_pct, snap_leaders, positions = _snap_index(roster, current_week)
    group_totals = defaultdict(lambda: defaultdict(lambda: defaultdict(float)))
    team_offense = defaultdict(lambda: defaultdict(float))
    team_defense = defaultdict(lambda: defaultdict(float))
    weekly = defaultdict(lambda: defaultdict(list))
    player_pos = {}

    for row in stats:
        if row.get("season_type") not in ("", "REG"):
            continue
        try:
            week = int(row["week"])
        except (TypeError, ValueError):
            continue
        if week >= current_week or week < 1:
            continue
        position = row.get("position") or ""
        if position not in {"QB", "RB", "WR", "TE", "FB"}:
            continue
        group = "RB" if position == "FB" else position
        team = canon_team(row.get("team") or "")
        defense = canon_team(row.get("opponent_team") or "")
        player_id = row.get("player_id") or ""
        player_pos[player_id] = group
        bucket = group_totals[group][defense]
        fields = {
            "rec_yards": num(row, "receiving_yards"),
            "receptions": num(row, "receptions"),
            "targets": num(row, "targets"),
            "rec_tds": num(row, "receiving_tds"),
            "rec_20": num(row, "receiving_20"),
            "rush_yards": num(row, "rushing_yards"),
            "carries": num(row, "carries"),
            "rush_tds": num(row, "rushing_tds"),
            "rush_10": num(row, "rushing_10"),
            "pass_yards": num(row, "passing_yards"),
            "attempts": num(row, "attempts"),
            "completions": num(row, "completions"),
            "pass_tds": num(row, "passing_tds"),
            "pass_20": num(row, "passing_20"),
            "sacks": num(row, "sacks_suffered"),
        }
        for key, value in fields.items():
            bucket[key] += value
        team_offense[team]["attempts"] += fields["attempts"]
        team_offense[team]["carries"] += fields["carries"]
        team_offense[team]["sacks"] += fields["sacks"]
        team_offense[team]["rush_yards"] += fields["rush_yards"]
        team_defense[defense]["attempts"] += fields["attempts"]
        team_defense[defense]["sacks"] += fields["sacks"]
        team_defense[defense]["qb_hits"] += num(row, "def_qb_hits")
        team_defense[defense]["rush_yards"] += fields["rush_yards"]
        team_defense[defense]["carries"] += fields["carries"]
        weekly[player_id]["attempts"].append((week, defense, fields["attempts"]))
        weekly[player_id]["carries"].append((week, defense, fields["carries"]))
        weekly[player_id]["targets"].append((week, defense, fields["targets"]))
        weekly[player_id]["touches"].append((week, defense, fields["carries"] + fields["targets"]))
        share = row.get("target_share")
        try:
            share_value = float(share) if share not in ("", None) else None
        except ValueError:
            share_value = None
        if share_value is not None:
            weekly[player_id]["target_share"].append((week, defense, share_value))
        yards = {
            "pass_yds": fields["pass_yards"],
            "pass_tds": fields["pass_tds"],
            "rush_yds": fields["rush_yards"],
            "rush_att": fields["carries"],
            "rec_yds": fields["rec_yards"],
            "receptions": fields["receptions"],
            "anytime_td": fields["rush_tds"] + fields["rec_tds"],
        }
        for market_id, value in yards.items():
            weekly[player_id][market_id].append((week, defense, value))
        pct = offense_pct.get((player_id, week))
        if pct is not None:
            weekly[player_id]["snap"].append((week, defense, pct))

    for player_id, weeks in first_allowed.get("players", {}).items():
        for week, info in weeks.items():
            weekly[player_id]["first"].append((int(week), canon_team(info.get("opp") or ""), 1.0))

    def per(group, defense, key):
        played = games_played.get(defense) or 0
        if not played:
            return None
        return group_totals[group][defense][key] / played

    def rate(group, defense, num_key, den_key):
        den = group_totals[group][defense][den_key]
        if not den:
            return None
        return group_totals[group][defense][num_key] / den

    groups = ("QB", "RB", "WR", "TE")
    defense_tables = {group: {} for group in groups}
    for group in groups:
        teams = [team for team in games_played if games_played[team]]
        for team in teams:
            defense_tables[group][team] = {
                "def_yards": per(group, team, "pass_yards" if group == "QB" else "rush_yards" if group == "RB" else "rec_yards"),
                "pass_yards": per(group, team, "pass_yards"),
                "rush_yards": per(group, team, "rush_yards"),
                "rec_yards": per(group, team, "rec_yards"),
                "explosive_pass": per(group, team, "pass_20"),
                "explosive_rush": per(group, team, "rush_10"),
                "explosive_rec": per(group, team, "rec_20"),
                "def_attempts": per(group, team, "attempts"),
                "def_carries": per(group, team, "carries"),
                "def_targets": per(group, team, "targets"),
                "def_receptions": per(group, team, "receptions"),
                "def_completion": rate(group, team, "completions", "attempts") if group == "QB" else rate(group, team, "receptions", "targets"),
                "def_ypa": rate(group, team, "pass_yards", "attempts"),
                "def_ypc": rate(group, team, "rush_yards", "carries"),
                "def_ypt": rate(group, team, "rec_yards", "targets"),
                "def_explosive": per(group, team, "pass_20" if group == "QB" else "rush_10" if group == "RB" else "rec_20"),
                "def_tds": per(group, team, "pass_tds" if group == "QB" else "rush_tds" if group == "RB" else "rec_tds"),
                "def_sack": rate(group, team, "sacks", "attempts") if group == "QB" else None,
                "def_rec_yards": per(group, team, "rec_yards") if group == "RB" else None,
                "skill_tds": (
                    (group_totals[group][team]["rush_tds"] + group_totals[group][team]["rec_tds"]) / games_played[team]
                    if games_played.get(team) else None
                ),
            }
            hits = team_defense[team]["qb_hits"]
            dropbacks = team_defense[team]["attempts"]
            defense_tables[group][team]["def_hit"] = (hits / dropbacks) if dropbacks else None
            allowed = first_allowed.get("allowed", {}).get(group, {})
            times = allowed.get(team, 0)
            defense_tables[group][team]["def_first"] = times / games_played[team]

    def pool(group, key, higher_is_better=True):
        values = [defense_tables[group][team][key] for team in defense_tables[group]]
        return [value for value in values if value is not None]

    # Legacy score: one generosity rank on the market's main counting stat.
    legacy_key = {
        "pass_yds": "def_yards", "pass_tds": "def_tds", "rush_yds": "def_yards",
        "rush_att": "def_carries", "rec_yds": "def_yards", "receptions": "def_receptions",
        "anytime_td": "def_tds", "first_td": "def_first",
    }
    legacy = {}
    for market_id, key in legacy_key.items():
        for group in groups:
            population = pool(group, key, True)
            legacy[(market_id, group)] = {
                team: rank_score(defense_tables[group][team][key], population, True)
                for team in defense_tables[group]
            }

    volume_pool = defaultdict(list)
    snap_pool = defaultdict(list)
    player_volume = {}
    for player_id, series in weekly.items():
        group = player_pos.get(player_id, "WR")
        record = {}
        for key in ("attempts", "carries", "targets", "touches"):
            played = [item[2] for item in sorted(series.get(key) or [], key=lambda item: item[0])]
            season = _mean(played)
            record[key] = {"season": season, "recent": _last(played, 5), "games": len(played)}
            if season is not None:
                volume_pool[(key, group)].append(season)
        snaps = [item[2] for item in sorted(series.get("snap") or [])]
        snap_season = _mean(snaps)
        record["snap"] = snap_season
        if snap_season is not None:
            snap_pool[group].append(snap_season)
        shares = [item[2] for item in sorted(series.get("target_share") or [])]
        record["target_share"] = _mean(shares)
        first_weeks = {item[0] for item in series.get("first") or []}
        played_weeks = {item[0] for item in series.get("touches") or []}
        chances = len(played_weeks) or len(snaps)
        rate = (len(first_weeks) / chances) if chances else None
        record["first_rate"] = {"season": rate, "recent": None, "games": chances}
        if rate is not None:
            volume_pool[("first_rate", group)].append(rate)
        player_volume[player_id] = record

    team_pass = {}
    team_rush = {}
    own_sack = {}
    for team, totals in team_offense.items():
        plays = totals["attempts"] + totals["carries"]
        if plays:
            team_pass[team] = totals["attempts"] / plays
            team_rush[team] = totals["carries"] / plays
        if totals["attempts"]:
            own_sack[team] = totals["sacks"] / totals["attempts"]
    opp_ypc = {}
    for team, totals in team_defense.items():
        if totals["carries"]:
            opp_ypc[team] = totals["rush_yards"] / totals["carries"]
    own_ypc = {}
    for team, totals in team_offense.items():
        if totals["carries"]:
            own_ypc[team] = totals["rush_yards"] / totals["carries"]

    carry_share = {}
    player_team = {}
    for row in stats:
        if row.get("player_id") and row.get("team"):
            player_team[row["player_id"]] = canon_team(row["team"])
    team_carries = defaultdict(float)
    player_carries = defaultdict(float)
    for player_id, series in weekly.items():
        team = player_team.get(player_id)
        if not team:
            continue
        total = sum(item[2] for item in series.get("carries") or [])
        player_carries[player_id] = total
        team_carries[team] += total
    for player_id, total in player_carries.items():
        team = player_team.get(player_id)
        if team and team_carries[team]:
            carry_share[player_id] = total / team_carries[team]

    personnel = {}
    vacated = {}
    teams = set(games_played) | {row["team"] for row in injuries}
    for team in teams:
        starters_cb = sorted(snap_leaders.get(team, {}).items(), key=lambda item: -item[1])[:2]
        starters_ol = sorted(snap_leaders.get(f"ol:{team}", {}).items(), key=lambda item: -item[1])[:5]
        cb_ids = {player_id for player_id, _snaps in starters_cb}
        ol_ids = {player_id for player_id, _snaps in starters_ol}
        team_rows = [row for row in injuries if row["team"] == team]
        cb_out = any(row["id"] in cb_ids and row["status"] in ("out", "doubtful") for row in team_rows)
        cb_questionable = any(row["id"] in cb_ids and row["status"] == "questionable" for row in team_rows)
        ol_out = sum(1 for row in team_rows if row["id"] in ol_ids and row["status"] in ("out", "doubtful"))
        personnel[team] = {
            "cb_known": bool(starters_cb),
            "ol_known": bool(starters_ol),
            "cb_out": cb_out,
            "cb_questionable": cb_questionable and not cb_out,
            "ol_out": ol_out,
        }
        gone = {row["id"] for row in team_rows if row["status"] in ("out", "doubtful")}
        by_group = defaultdict(float)
        if not injuries_known:
            personnel[team]["cb_known"] = False
            personnel[team]["ol_known"] = False
            continue
        for player_id in gone:
            group = player_pos.get(player_id) or ("RB" if positions.get(player_id) == "FB" else positions.get(player_id))
            if group not in {"QB", "RB", "WR", "TE"}:
                continue
            share = player_volume.get(player_id, {}).get("target_share")
            if group in {"WR", "TE", "RB"} and share:
                by_group[("target", group)] += share
            if group in {"RB", "QB"}:
                by_group[("carry", group)] += carry_share.get(player_id) or 0
            if group == "QB":
                attempts = player_volume.get(player_id, {}).get("attempts", {}).get("season") or 0
                by_group[("attempts", group)] += attempts
        vacated[team] = by_group

    rates = []
    for key in blitz:
        rates.append(blitz[key])
    blitz_median = sorted(rates)[len(rates) // 2] if rates else None

    return {
        "defense": defense_tables,
        "pools": {group: {key: pool(group, key) for key in next(iter(defense_tables[group].values()), {})} for group in groups},
        "legacy": legacy,
        "volume": player_volume,
        "volume_pool": volume_pool,
        "snap_pool": snap_pool,
        "team_pass": team_pass,
        "team_rush": team_rush,
        "own_sack": own_sack,
        "opp_ypc": opp_ypc,
        "own_ypc": own_ypc,
        "pass_pool": list(team_pass.values()),
        "rush_pool": list(team_rush.values()),
        "sack_pool": list(own_sack.values()),
        "ypc_pool": list(opp_ypc.values()),
        "own_ypc_pool": list(own_ypc.values()),
        "environment": environment,
        "personnel": personnel,
        "vacated": vacated,
        "weekly": weekly,
        "blitz": blitz,
        "blitz_median": blitz_median,
        "player_pos": player_pos,
        "carry_share": carry_share,
    }


def _node(value, population, higher_is_better=True, stat=None):
    if value is None:
        return None
    return {
        "value": value,
        "pool": population,
        "higher_is_better": higher_is_better,
        "stat": stat,
    }


def inputs_for(ctx: dict, market_id: str, position: str, player_id: str, team: str, opponent: str) -> dict:
    team = canon_team(team)
    opponent = canon_team(opponent)
    group = "RB" if position == "FB" else position if position in {"QB", "RB", "WR", "TE"} else "WR"
    defense_row = (ctx["defense"].get(group) or {}).get(opponent) or {}
    pools = (ctx["pools"].get(group) or {})
    stat_names = {
        "def_yards": "passing yards" if group == "QB" else "rushing yards" if group == "RB" else "receiving yards",
        "def_attempts": "pass attempts",
        "def_carries": "carries",
        "def_targets": "targets",
        "def_receptions": "receptions",
        "def_completion": "completion rate" if group == "QB" else "catch rate",
        "def_ypa": "yards per attempt",
        "def_ypc": "yards per carry",
        "def_ypt": "yards per target",
        "def_explosive": "explosive plays",
        "def_tds": "touchdowns",
        "def_sack": "sack",
        "def_hit": "quarterback-hit",
        "def_rec_yards": "running back receiving yards",
        "def_first": "first touchdowns",
    }
    defense = {}
    for key in WEIGHTS[market_id]:
        if not key.startswith("def_"):
            continue
        higher = key not in ("def_sack", "def_hit")
        defense[key] = _node(defense_row.get(key), pools.get(key) or [], higher, stat_names.get(key))
    if market_id in ("rush_yds", "rush_att"):
        defense["def_yards"] = _node(defense_row.get("rush_yards"), pools.get("rush_yards") or [], True, "rushing yards")
        defense["def_explosive"] = _node(defense_row.get("explosive_rush"), pools.get("explosive_rush") or [], True, "explosive runs")
    elif market_id in ("rec_yds", "receptions"):
        defense["def_yards"] = _node(defense_row.get("rec_yards"), pools.get("rec_yards") or [], True, "receiving yards")
        defense["def_explosive"] = _node(defense_row.get("explosive_rec"), pools.get("explosive_rec") or [], True, "explosive receptions")
    elif market_id == "anytime_td":
        defense["def_tds"] = _node(defense_row.get("skill_tds"), pools.get("skill_tds") or [], True, "touchdowns")
        explosive_key = "explosive_rush" if group in ("QB", "RB") else "explosive_rec"
        explosive_name = "explosive runs" if group in ("QB", "RB") else "explosive receptions"
        defense["def_explosive"] = _node(defense_row.get(explosive_key), pools.get(explosive_key) or [], True, explosive_name)

    volume_record = ctx["volume"].get(player_id) or {}
    volume = {}
    for key in ("attempts", "carries", "targets", "touches", "first_rate"):
        season = (volume_record.get(key) or {}).get("season")
        pool_key = (key, group)
        volume[key] = _node(season, ctx["volume_pool"].get(pool_key) or [])
    volume["snap"] = _node(volume_record.get("snap"), ctx["snap_pool"].get(group) or [])

    recent_key = VOLUME_KEY[market_id]
    recent_source = volume_record.get(recent_key) or {}
    env = ctx["environment"].get(team) or {}
    weather = None
    if env:
        weather = {
            "indoors": env.get("indoors"),
            "wind": env.get("wind"),
            "precip": env.get("precip"),
            "chance": env.get("chance"),
        }
    totals = [item["total"] for item in ctx["environment"].values() if item.get("total") is not None]
    implieds = [item["implied"] for item in ctx["environment"].values() if item.get("implied") is not None]

    style = _style_for(ctx, market_id, player_id, opponent)
    vacated_key = {
        "attempts": ("attempts", group),
        "carries": ("carry", group),
        "targets": ("target", group),
        "touches": ("target", group),
        "first_rate": ("target", group),
    }[VOLUME_KEY[market_id]]
    known = ctx["vacated"].get(team)
    if known is None or VOLUME_KEY[market_id] == "attempts":
        # Quarterback attempts are not a share, so they are not treated as vacated.
        raw_vacated = None
    elif VOLUME_KEY[market_id] in ("touches", "first_rate"):
        raw_vacated = known.get(("carry", group), 0) + known.get(("target", group), 0)
    else:
        raw_vacated = known.get(vacated_key, 0)

    own_parts = [
        rank_score(ctx["opp_ypc"].get(opponent), ctx["ypc_pool"], True),
        rank_score(ctx["own_ypc"].get(team), ctx.get("own_ypc_pool") or [], True),
    ]
    own_parts = [part for part in own_parts if part is not None]
    front_score = round(sum(own_parts) / len(own_parts)) if own_parts else None
    own_sack = ctx["own_sack"].get(team)
    own_people = ctx["personnel"].get(team) or {}
    opp_people = ctx["personnel"].get(opponent) or {}
    return {
        "defense": defense,
        "volume": volume,
        "recent": {
            "recent": recent_source.get("recent"),
            "season": recent_source.get("season"),
            "games": recent_source.get("games"),
        },
        "team_rate": {
            "pass": _node(ctx["team_pass"].get(team), ctx["pass_pool"]),
            "rush": _node(ctx["team_rush"].get(team), ctx["rush_pool"]),
        },
        "vacated": raw_vacated,
        "protection": {
            "sack_rate": _node(own_sack, ctx["sack_pool"], False, "sack"),
        },
        "front_score": front_score,
        "total": _node(env.get("total"), totals),
        "implied": _node(env.get("implied"), implieds),
        "spread": env.get("spread"),
        "weather": weather,
        "style": style,
        "personnel": {
            "cb_known": bool(opp_people.get("cb_known")),
            "cb_out": bool(opp_people.get("cb_out")),
            "cb_questionable": bool(opp_people.get("cb_questionable")),
            "ol_known": bool(own_people.get("ol_known")),
            "ol_out": int(own_people.get("ol_out") or 0),
        },
        "prop_line": None,
    }


def _style_for(ctx, market_id, player_id, opponent):
    median = ctx.get("blitz_median")
    blitz = ctx.get("blitz") or {}
    if median is None:
        return None
    opp_weeks = [rate for (team, _week), rate in blitz.items() if team == canon_team(opponent)]
    if not opp_weeks:
        return None
    opp_rate = sum(opp_weeks) / len(opp_weeks)
    high = opp_rate >= median
    series = (ctx["weekly"].get(player_id) or {}).get(market_id) or []
    if market_id == "first_td":
        return None
    faced = []
    season_values = []
    for week, opp, value in series:
        rate = blitz.get((opp, week))
        season_values.append(value)
        if rate is None:
            continue
        if (rate >= median) == high:
            faced.append(value)
    if len(faced) < 3 or not season_values:
        return {"relevant": False}
    season = sum(season_values) / len(season_values)
    return {
        "relevant": True,
        "games": len(faced),
        "season": season,
        "bin": sum(faced) / len(faced),
    }


def matchup_for(ctx: dict, market_id: str, position: str, player_id: str, team: str, opponent: str) -> dict:
    inputs = inputs_for(ctx, market_id, position, player_id, team, opponent)
    result = score_from_inputs(market_id, position, inputs)
    group = "RB" if position == "FB" else position if position in {"QB", "RB", "WR", "TE"} else "WR"
    legacy = (ctx.get("legacy") or {}).get((market_id, group), {}).get(canon_team(opponent))
    result["legacyScore"] = legacy
    result["summary"] = result["summary"]
    return result
