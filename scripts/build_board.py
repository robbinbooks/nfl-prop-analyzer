#!/usr/bin/env python3
"""Build the Week board from nflverse schedule, roster, and weekly player stats.

Lines are a season-average baseline (nearest half-point), not sportsbook prices.
Hit rate is how often the player cleared that line. Matchup is a separate 0–100
score for how favorable the opponent and game situation are for that prop.
"""

from __future__ import annotations

import csv
import json
import math
import re
import subprocess
import urllib.request
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "raw"
OUT = ROOT / "web" / "data" / "board.json"
SEASON = 2026

SOURCES = {
    "games.csv": "https://github.com/nflverse/nflverse-data/releases/download/schedules/games.csv",
    "roster_2026.csv": "https://github.com/nflverse/nflverse-data/releases/download/rosters/roster_2026.csv",
    "stats_player_week_2026.csv": "https://github.com/nflverse/nflverse-data/releases/download/stats_player/stats_player_week_2026.csv",
    "snap_counts_2026.csv": "https://github.com/nflverse/nflverse-data/releases/download/snap_counts/snap_counts_2026.csv",
    "play_by_play_2026.csv": "https://github.com/nflverse/nflverse-data/releases/download/pbp/play_by_play_2026.csv",
}

NICKNAMES = {
    "ARI": "Cardinals", "ATL": "Falcons", "BAL": "Ravens", "BUF": "Bills",
    "CAR": "Panthers", "CHI": "Bears", "CIN": "Bengals", "CLE": "Browns",
    "DAL": "Cowboys", "DEN": "Broncos", "DET": "Lions", "GB": "Packers",
    "HOU": "Texans", "IND": "Colts", "JAX": "Jaguars", "KC": "Chiefs",
    "LV": "Raiders", "LAC": "Chargers", "LA": "Rams", "LAR": "Rams", "MIA": "Dolphins",
    "MIN": "Vikings", "NE": "Patriots", "NO": "Saints", "NYG": "Giants",
    "NYJ": "Jets", "PHI": "Eagles", "PIT": "Steelers", "SEA": "Seahawks",
    "SF": "49ers", "TB": "Buccaneers", "TEN": "Titans", "WAS": "Commanders",
}

MARKETS = [
    {
        "id": "rec_yds",
        "label": "Rec Yds",
        "unit": "rec yds",
        "stat_label": "receiving yards",
        "positions": {"WR", "TE", "RB"},
        "value": lambda r: num(r, "receiving_yards"),
        "played": lambda r: num(r, "targets") > 0 or num(r, "receptions") > 0,
        "volume": lambda r: num(r, "targets"),
        "min_volume": 25,
        "min_games": 4,
        "group": "position",
        "count_snaps": True,
    },
    {
        "id": "receptions",
        "label": "Receptions",
        "unit": "rec",
        "stat_label": "receptions",
        "positions": {"WR", "TE", "RB"},
        "value": lambda r: num(r, "receptions"),
        "played": lambda r: num(r, "targets") > 0 or num(r, "receptions") > 0,
        "volume": lambda r: num(r, "targets"),
        "min_volume": 25,
        "min_games": 4,
        "group": "position",
        "count_snaps": True,
    },
    {
        "id": "rush_yds",
        "label": "Rush Yds",
        "unit": "rush yds",
        "stat_label": "rushing yards",
        "positions": {"RB", "QB", "WR"},
        "value": lambda r: num(r, "rushing_yards"),
        "played": lambda r: num(r, "carries") > 0,
        "volume": lambda r: num(r, "carries"),
        "min_volume": 25,
        "min_games": 4,
        "group": "position",
        "count_snaps": True,
        "snap_positions": {"RB", "QB", "WR"},
    },
    {
        "id": "rush_att",
        "label": "Rush Att",
        "unit": "rush att",
        "stat_label": "rushing attempts",
        "positions": {"RB", "QB", "WR"},
        "value": lambda r: num(r, "carries"),
        "played": lambda r: num(r, "carries") > 0,
        "volume": lambda r: num(r, "carries"),
        "min_volume": 25,
        "min_games": 4,
        "group": "position",
        "count_snaps": True,
        "snap_positions": {"RB", "QB", "WR"},
    },
    {
        "id": "pass_yds",
        "label": "Pass Yds",
        "unit": "pass yds",
        "stat_label": "passing yards",
        "positions": {"QB"},
        "value": lambda r: num(r, "passing_yards"),
        "played": lambda r: num(r, "attempts") > 0,
        "volume": lambda r: num(r, "attempts"),
        "min_volume": 120,
        "min_games": 4,
        "group": "QB",
    },
    {
        "id": "pass_tds",
        "label": "Pass TDs",
        "unit": "pass TD",
        "stat_label": "passing touchdowns",
        "positions": {"QB"},
        "value": lambda r: num(r, "passing_tds"),
        "played": lambda r: num(r, "attempts") > 0,
        "volume": lambda r: num(r, "attempts"),
        "min_volume": 120,
        "min_games": 4,
        "group": "QB",
    },
    {
        "id": "anytime_td",
        "label": "Anytime TD",
        "unit": "TD",
        "stat_label": "touchdowns",
        "positions": {"WR", "RB", "TE", "QB"},
        "value": lambda r: num(r, "rushing_tds") + num(r, "receiving_tds"),
        "played": lambda r: num(r, "carries") + num(r, "targets") + num(r, "attempts") > 0,
        "volume": lambda r: num(r, "carries") + num(r, "targets"),
        "min_volume": 15,
        "min_games": 4,
        "group": "position",
    },
    {
        "id": "first_td",
        "label": "First TD",
        "unit": "TD",
        "stat_label": "first touchdowns",
        "positions": {"QB", "RB", "WR", "TE", "FB"},
        "value": lambda r: 0,
        "played": lambda r: False,
        "volume": lambda r: 0,
        "min_volume": 0,
        "min_games": 1,
        "group": "position",
        "kind": "first_td",
    },
]


def num(row: dict, key: str) -> float:
    raw = row.get(key) or 0
    try:
        return float(raw)
    except (TypeError, ValueError):
        return 0.0


def curl_bytes(url: str, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    result = subprocess.run(
        ["curl", "-fsSL", "-o", str(dest), url],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    if result.returncode != 0:
        raise RuntimeError(result.stderr.strip() or f"download failed: {url}")


def espn_player_id(athlete: dict) -> str:
    for link in athlete.get("links") or []:
        href = link.get("href") or ""
        match = re.search(r"/id/(\d+)", href)
        if match:
            return match.group(1)
    return ""


def current_outs(week: int, roster_rows: list[dict]) -> dict[str, dict]:
    """Game-status Out for this week. nflverse when the report is posted, otherwise ESPN."""
    injury_file = RAW / "injuries_2026.csv"
    try:
        curl_bytes(
            "https://github.com/nflverse/nflverse-data/releases/download/injuries/injuries_2026.csv",
            injury_file,
        )
    except RuntimeError as error:
        print(f"injury download skipped: {error}")

    outs: dict[str, dict] = {}
    if injury_file.exists():
        with injury_file.open(newline="") as handle:
            week_rows = [
                row for row in csv.DictReader(handle)
                if row.get("season_type") in ("", "REG") and row.get("week") == str(week)
            ]
        posted = [row for row in week_rows if (row.get("report_status") or "").strip()]
        if posted:
            for row in posted:
                if row["report_status"].strip().lower() != "out" or not row.get("gsis_id"):
                    continue
                outs[row["gsis_id"]] = {
                    "status": "Out",
                    "detail": (row.get("report_primary_injury") or "").strip(),
                }
            print(f"nflverse week {week} outs {len(outs)}")
            return outs

    ordered = sorted(roster_rows, key=lambda row: int(row.get("week") or 0))
    espn_to_gsis = {
        row["espn_id"]: row["gsis_id"]
        for row in ordered
        if row.get("espn_id") and row.get("gsis_id")
    }
    names = {
        (row.get("team"), (row.get("full_name") or "").lower()): row.get("gsis_id")
        for row in ordered
        if row.get("gsis_id")
    }
    espn_path = RAW / "espn_injuries.json"
    try:
        curl_bytes("https://site.api.espn.com/apis/site/v2/sports/football/nfl/injuries", espn_path)
    except RuntimeError as error:
        print(f"injury download skipped: {error}")
    if not espn_path.exists():
        return outs
    try:
        feed = json.loads(espn_path.read_text())
    except json.JSONDecodeError as error:
        print(f"injury feed skipped: {error}")
        return outs

    for team in feed.get("injuries") or []:
        for item in team.get("injuries") or []:
            if (item.get("status") or "").strip().lower() != "out":
                continue
            athlete = item.get("athlete") or {}
            gsis = espn_to_gsis.get(espn_player_id(athlete))
            if not gsis:
                abbr = ((athlete.get("team") or {}).get("abbreviation") or "").upper()
                if abbr == "WSH":
                    abbr = "WAS"
                if abbr == "LAR":
                    abbr = "LA"
                gsis = names.get((abbr, (athlete.get("displayName") or "").lower()))
            if not gsis:
                continue
            detail = ""
            details = item.get("details") or {}
            if isinstance(details, dict):
                detail = (details.get("type") or "").strip()
            outs[gsis] = {"status": "Out", "detail": detail}
    print(f"espn outs matched {len(outs)}")
    return outs


def download() -> None:
    RAW.mkdir(parents=True, exist_ok=True)
    for name, url in SOURCES.items():
        dest = RAW / name
        if dest.exists() and dest.stat().st_size > 0:
            continue
        print(f"downloading {name}")
        try:
            urllib.request.urlretrieve(url, dest)
        except Exception as error:
            print(f"download retry for {name}: {error}")
            curl_bytes(url, dest)


def canon_team(code: str) -> str:
    return "LA" if code == "LAR" else code


def assign_roles(chart: list[dict], unavailable: set[str], extras: list[tuple[str, str, str, float]]) -> dict[str, str]:
    """Number available WR, RB, and TE players for this week.

    chart rows are team, pos, rank, and gsis. Players in unavailable are skipped,
    so the next player on the chart becomes WR1, RB1, or TE1. extras are players
    the chart does not list: gsis, team, pos, usage. Higher usage is numbered next.
    """
    grouped: dict[tuple[str, str], list[tuple[int, str]]] = defaultdict(list)
    for row in chart:
        pos = row.get("pos") or ""
        gsis = row.get("gsis") or ""
        if pos not in {"WR", "RB", "TE"} or not gsis or gsis in unavailable:
            continue
        try:
            rank = int(row.get("rank") or 99)
        except (TypeError, ValueError):
            rank = 99
        grouped[(canon_team(row.get("team") or ""), pos)].append((rank, gsis))

    roles: dict[str, str] = {}
    cursor: dict[tuple[str, str], int] = {}
    seen: dict[tuple[str, str], set[str]] = defaultdict(set)
    for key, items in grouped.items():
        number = 1
        for _rank, gsis in sorted(items):
            if gsis in seen[key]:
                continue
            seen[key].add(gsis)
            roles[gsis] = f"{key[1]}{number}"
            number += 1
        cursor[key] = number

    pending: dict[tuple[str, str], list[tuple[float, str]]] = defaultdict(list)
    for gsis, team, pos, usage in extras:
        if pos not in {"WR", "RB", "TE"} or not gsis or gsis in unavailable or gsis in roles:
            continue
        key = (canon_team(team), pos)
        if gsis in seen[key]:
            continue
        pending[key].append((-(usage or 0), gsis))
    for key, items in pending.items():
        number = cursor.get(key, 1)
        for _usage, gsis in sorted(items):
            if gsis in seen[key]:
                continue
            seen[key].add(gsis)
            roles[gsis] = f"{key[1]}{number}"
            number += 1
    return roles


def latest_skill_chart(path: Path) -> list[dict]:
    """Wide receivers, running backs, and tight ends from the newest chart snapshot."""
    latest = ""
    kept: list[dict] = []
    with path.open(newline="") as handle:
        for row in csv.DictReader(handle):
            stamp = row.get("dt") or ""
            if stamp > latest:
                latest = stamp
                kept = []
            if stamp != latest or row.get("pos_abb") not in {"WR", "RB", "TE"}:
                continue
            kept.append({
                "team": row.get("team") or "",
                "pos": row.get("pos_abb") or "",
                "rank": row.get("pos_rank") or "",
                "gsis": row.get("gsis_id") or "",
            })
    print(f"depth chart {latest} skill rows {len(kept)}")
    return kept


def ensure_depth_chart() -> Path | None:
    dest = RAW / "depth_charts_2026.csv"
    fresh = dest.exists() and dest.stat().st_size > 0 and (datetime.now().timestamp() - dest.stat().st_mtime) < 18 * 3600
    if fresh:
        return dest
    try:
        curl_bytes(
            "https://github.com/nflverse/nflverse-data/releases/download/depth_charts/depth_charts_2026.csv",
            dest,
        )
    except RuntimeError as error:
        print(f"depth chart download skipped: {error}")
    if dest.exists() and dest.stat().st_size > 0:
        return dest
    return None


def week_unavailable(week: int, outs: dict[str, dict]) -> set[str]:
    """Players who will not start. Out and doubtful come off the weekly chart."""
    unavailable = set(outs)
    injury_file = RAW / "injuries_2026.csv"
    if not injury_file.exists():
        return unavailable
    with injury_file.open(newline="") as handle:
        week_rows = [
            row for row in csv.DictReader(handle)
            if row.get("season_type") in ("", "REG") and row.get("week") == str(week)
        ]
    posted = [row for row in week_rows if (row.get("report_status") or "").strip()]
    if not posted:
        return unavailable
    for row in posted:
        status = row["report_status"].strip().lower()
        if status in {"out", "doubtful"} and row.get("gsis_id"):
            unavailable.add(row["gsis_id"])
    return unavailable


def offensive_snaps(roster_rows: list[dict]) -> dict[tuple[str, int], dict]:
    """Games with an offensive snap, keyed by gsis id and week.

    A receiving game with snaps but no target and no yard is still a played game.
    Special-teams and defensive snaps do not count.
    """
    pfr_to_gsis = {}
    name_team = {}
    for row in roster_rows:
        if row.get("pfr_id") and row.get("gsis_id"):
            pfr_to_gsis[row["pfr_id"]] = row["gsis_id"]
        if row.get("full_name") and row.get("gsis_id") and row.get("team"):
            name_team[(row["full_name"].lower(), row["team"])] = row["gsis_id"]

    played: dict[tuple[str, int], dict] = {}
    snap_file = RAW / "snap_counts_2026.csv"
    if not snap_file.exists():
        return played
    for snap in read_csv("snap_counts_2026.csv"):
        if snap.get("game_type") not in ("", "REG") or num(snap, "offense_snaps") <= 0:
            continue
        week = int(snap["week"])
        gsis = pfr_to_gsis.get(snap.get("pfr_player_id") or "")
        if not gsis:
            gsis = name_team.get(((snap.get("player") or "").lower(), snap.get("team")))
        if not gsis:
            continue
        played[(gsis, week)] = {
            "team": canon_team(snap.get("team") or ""),
            "opp": canon_team(snap.get("opponent") or ""),
        }
    return played


def td_group(position: str) -> str | None:
    if position in {"WR", "RB", "TE"}:
        return position
    if position == "QB":
        return "QB"
    if position == "FB":
        return "RB"
    return None


def first_touchdowns(current_week: int, roster: list[dict], stats: list[dict], games: list[dict]) -> tuple[dict, dict]:
    """First touchdown of each played game.

    The scorer is the player credited on the play, including returns and
    defensive scores. The passer is not the scorer.
    """
    position_of: dict[str, str] = {}
    for row in roster:
        if row.get("gsis_id") and row.get("position"):
            position_of[row["gsis_id"]] = row["position"]
    for row in stats:
        if row.get("player_id") and row.get("position"):
            position_of.setdefault(row["player_id"], row["position"])

    opponent: dict[tuple[int, str], str] = {}
    for game in games:
        if game.get("game_type") != "REG" or game.get("season") != str(SEASON):
            continue
        week = int(game["week"])
        if week >= current_week:
            continue
        home = canon_team(game["home_team"])
        away = canon_team(game["away_team"])
        opponent[(week, home)] = away
        opponent[(week, away)] = home

    earliest: dict[str, tuple] = {}
    pbp_file = RAW / "play_by_play_2026.csv"
    if pbp_file.exists():
        wanted = {"season", "season_type", "week", "game_id", "play_id", "touchdown", "td_player_id", "td_team", "posteam"}
        with pbp_file.open(newline="") as handle:
            reader = csv.reader(handle)
            header = next(reader)
            index = {name: i for i, name in enumerate(header) if name in wanted}

            def column(row: list[str], name: str) -> str:
                slot = index.get(name)
                if slot is None or slot >= len(row):
                    return ""
                return row[slot]

            for row in reader:
                if column(row, "season") not in ("", str(SEASON)):
                    continue
                if column(row, "season_type") not in ("", "REG"):
                    continue
                if column(row, "touchdown") not in ("1", "1.0"):
                    continue
                player_id = column(row, "td_player_id")
                if not player_id:
                    continue
                try:
                    week = int(column(row, "week"))
                    play_id = float(column(row, "play_id") or 0)
                except ValueError:
                    continue
                if week >= current_week or week < 1:
                    continue
                game_id = column(row, "game_id")
                team = canon_team(column(row, "td_team") or column(row, "posteam"))
                previous = earliest.get(game_id)
                if previous is None or play_id < previous[0]:
                    earliest[game_id] = (play_id, week, player_id, team)

    by_player: dict[str, dict[int, dict]] = defaultdict(dict)
    allowed: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    for _play_id, week, player_id, team in earliest.values():
        opp = opponent.get((week, team), "")
        by_player[player_id][week] = {"team": team, "opp": opp}
        group = td_group(position_of.get(player_id, ""))
        if group and opp:
            allowed[group][opp] += 1
    print(f"first touchdowns {len(earliest)}")
    return by_player, allowed


def read_csv(name: str) -> list[dict]:
    with (RAW / name).open(newline="") as handle:
        return list(csv.DictReader(handle))


def ordinal(n: int) -> str:
    if 10 <= n % 100 <= 20:
        suffix = "th"
    else:
        suffix = {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suffix}"


def nearest_half(avg: float) -> float:
    base = math.floor(avg)
    candidates = [c for c in (base - 0.5, base + 0.5, base + 1.5) if c > 0]
    if not candidates:
        return 0.5
    return min(candidates, key=lambda c: (abs(c - avg), c))


def generosity(per_game: dict[str, float]) -> tuple[dict[str, int], dict[str, int], int]:
    items = sorted(per_game.items(), key=lambda kv: (-kv[1], kv[0]))
    rank: dict[str, int] = {}
    index = 0
    while index < len(items):
        end = index
        while end + 1 < len(items) and items[end + 1][1] == items[index][1]:
            end += 1
        for cursor in range(index, end + 1):
            rank[items[cursor][0]] = index + 1
        index = end + 1
    count = len(items)
    scores = {
        team: round(100 * (count - place) / (count - 1)) if count > 1 else 50
        for team, place in rank.items()
    }
    return scores, rank, count


def fmt_num(value: float) -> str:
    if abs(value - round(value)) < 0.05:
        return str(int(round(value)))
    return f"{value:.1f}"


def active_roster(roster: list[dict], week: int) -> dict[str, dict]:
    """Active players for the slate.

    nflverse keeps a full roster on the latest week only. Earlier weeks shrink
    to a handful of cuts and trades, which would wipe the board on Monday.
    """
    by_week: dict[str, dict[str, dict]] = defaultdict(dict)
    for row in roster:
        if row.get("status") != "ACT" or not row.get("gsis_id"):
            continue
        by_week[row.get("week") or ""].setdefault(row["gsis_id"], row)
    preferred = by_week.get(str(week), {})
    if len(preferred) >= 400:
        return preferred
    full = [
        (int(key), rows)
        for key, rows in by_week.items()
        if key.isdigit() and len(rows) >= 400
    ]
    if not full:
        return preferred
    chosen_week, rows = max(full)
    print(f"roster week {chosen_week} active players {len(rows)} for week {week} slate")
    return rows


def show_team(code: str) -> str:
    return "LAR" if code == "LA" else code


def main() -> None:
    download()
    games = read_csv("games.csv")
    roster = read_csv("roster_2026.csv")
    stats = read_csv("stats_player_week_2026.csv")

    season_games = [
        game for game in games
        if game["season"] == str(SEASON) and game["game_type"] == "REG"
    ]
    open_weeks = sorted({int(game["week"]) for game in season_games if not game["home_score"]})
    current_week = open_weeks[0] if open_weeks else max(int(game["week"]) for game in season_games)
    played_games = [
        game for game in season_games
        if game["home_score"] and int(game["week"]) < current_week
    ]
    slate = [game for game in season_games if int(game["week"]) == current_week]
    slate_days = sorted(game["gameday"] for game in slate)

    team_game: dict[str, dict] = {}
    for game in slate:
        team_game[game["home_team"]] = {"opp": game["away_team"], "home": True}
        team_game[game["away_team"]] = {"opp": game["home_team"], "home": False}

    site: dict[tuple[int, str], bool] = {}
    for game in played_games:
        week = int(game["week"])
        site[(week, game["home_team"])] = True
        site[(week, game["away_team"])] = False

    games_played: dict[str, int] = defaultdict(int)
    for game in played_games:
        games_played[game["home_team"]] += 1
        games_played[game["away_team"]] += 1

    roster_now = active_roster(roster, current_week)

    outs = current_outs(current_week, roster)

    by_player: dict[str, list[dict]] = defaultdict(list)
    for row in stats:
        if row.get("season_type") not in ("", "REG") or int(row["week"]) >= current_week:
            continue
        by_player[row["player_id"]].append(row)

    snaps = offensive_snaps(roster)
    print(f"offensive snap games {len(snaps)}")
    first_by_player, first_allowed = first_touchdowns(current_week, roster, stats, games)
    from matchup_engine import OMITTED, build_context, load_blitz, load_environment, load_injuries, matchup_for

    print("building matchup context")
    matchup_context = build_context(
        stats,
        roster,
        games_played,
        current_week,
        {"players": first_by_player, "allowed": first_allowed},
        load_environment(),
        load_injuries(current_week),
        load_blitz(current_week),
        injuries_known=(RAW / "injuries_2026.csv").exists(),
    )
    usage: dict[str, float] = defaultdict(float)
    for player_id, rows in by_player.items():
        for row in rows:
            position = row.get("position") or ""
            if position in {"WR", "TE"}:
                usage[player_id] += num(row, "targets")
            elif position == "RB":
                usage[player_id] += num(row, "carries")
    chart_path = ensure_depth_chart()
    chart = latest_skill_chart(chart_path) if chart_path else []
    extras = []
    for player_id, active in roster_now.items():
        position = active.get("position") or ""
        if position in {"WR", "RB", "TE"}:
            extras.append((player_id, active.get("team") or "", position, usage.get(player_id, 0)))
    roles = assign_roles(chart, week_unavailable(current_week, outs), extras)
    print(f"starting roles {len(roles)}")

    player_ids = set(by_player)
    player_ids.update(player_id for player_id, _week in snaps if player_id in roster_now)
    player_ids.update(player_id for player_id in first_by_player if player_id in roster_now)

    players = []
    for player_id in player_ids:
        rows = by_player.get(player_id, [])
        active = roster_now.get(player_id)
        if not active:
            continue
        rows.sort(key=lambda row: int(row["week"]))
        team = active["team"]
        game = team_game.get(team)
        if not game:
            continue
        latest = rows[-1] if rows else {}
        name = latest.get("player_display_name") or active.get("full_name") or latest.get("player_name")
        position = active.get("position") or latest.get("position")
        headshot = active.get("headshot_url") or latest.get("headshot_url") or ""
        stats_by_week = {int(row["week"]): row for row in rows}
        markets_out = {}
        for market in MARKETS:
            if position not in market["positions"]:
                continue
            logs = []
            volume = 0.0
            if market.get("kind") == "first_td":
                seen: set[int] = set()
                if position in market["positions"]:
                    for row in rows:
                        week = int(row["week"])
                        touched = (
                            num(row, "carries") + num(row, "targets") + num(row, "attempts") > 0
                            or num(row, "rushing_yards") + num(row, "receiving_yards") > 0
                        )
                        if not touched:
                            continue
                        seen.add(week)
                        logs.append({
                            "week": week,
                            "opp": show_team(row["opponent_team"]),
                            "home": site.get((week, row["team"]), False),
                            "value": 1.0 if week in first_by_player.get(player_id, {}) else 0.0,
                        })
                    for week in range(1, current_week):
                        snap = snaps.get((player_id, week))
                        if not snap or week in seen:
                            continue
                        seen.add(week)
                        logs.append({
                            "week": week,
                            "opp": show_team(snap["opp"]),
                            "home": site.get((week, snap["team"]), False),
                            "value": 1.0 if week in first_by_player.get(player_id, {}) else 0.0,
                        })
                for week, info in first_by_player.get(player_id, {}).items():
                    if week in seen:
                        continue
                    logs.append({
                        "week": week,
                        "opp": show_team(info["opp"]),
                        "home": site.get((week, info["team"]), False),
                        "value": 1.0,
                    })
                logs.sort(key=lambda entry: entry["week"])
                volume = float(len(logs))
                # First TD is only for offensive players who have scored one.
                if not any(entry["value"] >= 1 for entry in logs):
                    continue
            else:
                for row in rows:
                    if not market["played"](row):
                        continue
                    volume += market["volume"](row)
                    logs.append({
                        "week": int(row["week"]),
                        "opp": show_team(row["opponent_team"]),
                        "home": site.get((int(row["week"]), row["team"]), False),
                        "value": market["value"](row),
                    })
                snap_positions = market.get("snap_positions", market["positions"])
                if market.get("count_snaps") and position in snap_positions:
                    # An offensive snap with no production in this stat is a played 0.
                    # Receiving uses targets and yards. Rushing uses carries, for
                    # running backs, quarterbacks, and receivers. A week already logged stays.
                    seen = {entry["week"] for entry in logs}
                    for week in range(1, current_week):
                        snap = snaps.get((player_id, week))
                        if not snap or week in seen:
                            continue
                        stat = stats_by_week.get(week, {})
                        logs.append({
                            "week": week,
                            "opp": show_team(snap["opp"]),
                            "home": site.get((week, snap["team"]), False),
                            "value": market["value"](stat),
                        })
                    logs.sort(key=lambda entry: entry["week"])
            # Full sample stays on the board. One played game stays only when the
            # sportsbook has a line, so a new starter is not hidden.
            qualified = len(logs) >= market["min_games"] and volume >= market["min_volume"]
            if not qualified and not logs:
                continue
            # Home/away for past games is display-only; this week is what the card uses.
            values = [entry["value"] for entry in logs]
            average = sum(values) / len(values) if values else 0
            result = matchup_for(
                matchup_context,
                market["id"],
                position,
                player_id,
                team,
                game["opp"],
            )
            result.pop("legacyScore", None)
            markets_out[market["id"]] = {
                "line": 0.5 if market.get("kind") == "first_td" else nearest_half(average),
                "seasonAvg": round(average, 2),
                "qualified": qualified,
                "games": len(logs),
                "logs": logs,
                "matchup": {
                    "score": result["score"],
                    "label": result["label"],
                    "summary": result["summary"],
                    "reasons": result["reasons"],
                    "unavailable": result["unavailable"],
                    "blurb": result["summary"],
                },
            }
        if not markets_out:
            continue
        players.append({
            "id": player_id,
            "name": name,
            "pos": position,
            "team": show_team(team),
            "club": NICKNAMES.get(team, ""),
            "opponent": show_team(game["opp"]),
            "home": game["home"],
            "headshot": headshot,
            "injury": outs.get(player_id),
            "role": roles.get(player_id),
            "markets": markets_out,
        })

    players.sort(key=lambda player: player["name"])
    payload = {
        "season": SEASON,
        "week": current_week,
        "throughWeek": current_week - 1,
        "slateStart": slate_days[0] if slate_days else "",
        "slateEnd": slate_days[-1] if slate_days else "",
        "generatedAt": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "source": "nflverse weekly player stats, rosters, schedules, snap counts, and charting",
        "matchupModel": {"version": 2, "weights": "scripts/matchup_engine.py", "omitted": OMITTED},
        "markets": [
            {"id": market["id"], "label": market["label"], "unit": market["unit"]}
            for market in MARKETS
        ],
        "players": players,
    }
    from attach_lines import attach

    attach(payload)
    for player in payload["players"]:
        player["markets"] = {
            market_id: market
            for market_id, market in player["markets"].items()
            if market.pop("qualified") or market.get("sportsbook")
        }
    payload["players"] = [player for player in payload["players"] if player["markets"]]
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(payload, separators=(",", ":")))
    kept = payload["players"]
    counts = {market["id"]: sum(1 for player in kept if market["id"] in player["markets"]) for market in MARKETS}
    print(f"week {current_week} players {len(kept)} teams {len({p['team'] for p in kept})} counts {counts}")
    print(f"wrote {OUT}")
    from build_slate import main as build_slate

    build_slate()


if __name__ == "__main__":
    main()
