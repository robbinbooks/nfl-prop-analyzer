#!/usr/bin/env python3
"""Build the NBA prop board from ESPN scoreboard, rosters, and gamelogs.

Lines start as a season-average baseline (nearest half-point). Hit rate is how
often the player cleared that line. Matchup is a separate 0–100 score for how
favorable the opponent and game situation are for that prop.
"""

from __future__ import annotations

import json
import math
import re
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from attach_lines import attach
from matchup_engine import OMITTED, matchup_for

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "raw"
OUT = ROOT / "web" / "data" / "board.json"
EASTERN = ZoneInfo("America/New_York")
UA = {"User-Agent": "nba-prop-analyzer/0.1 (+local research board)"}

MARKETS = [
    {"id": "pts", "label": "Points", "unit": "pts", "min_avg": 8.0, "min_games": 3},
    {"id": "reb", "label": "Rebounds", "unit": "reb", "min_avg": 3.0, "min_games": 3},
    {"id": "ast", "label": "Assists", "unit": "ast", "min_avg": 2.0, "min_games": 3},
    {"id": "fg3m", "label": "Threes", "unit": "3PM", "min_avg": 0.8, "min_games": 3},
    {"id": "stl", "label": "Steals", "unit": "stl", "min_avg": 0.7, "min_games": 3},
    {"id": "blk", "label": "Blocks", "unit": "blk", "min_avg": 0.6, "min_games": 3},
    {"id": "pra", "label": "PRA", "unit": "PRA", "min_avg": 15.0, "min_games": 3},
    {"id": "pr", "label": "Pts+Reb", "unit": "P+R", "min_avg": 12.0, "min_games": 3},
    {"id": "pa", "label": "Pts+Ast", "unit": "P+A", "min_avg": 12.0, "min_games": 3},
    {"id": "ra", "label": "Reb+Ast", "unit": "R+A", "min_avg": 6.0, "min_games": 3},
]

NICKNAMES = {
    "ATL": "Hawks", "BOS": "Celtics", "BKN": "Nets", "CHA": "Hornets",
    "CHI": "Bulls", "CLE": "Cavaliers", "DAL": "Mavericks", "DEN": "Nuggets",
    "DET": "Pistons", "GSW": "Warriors", "HOU": "Rockets", "IND": "Pacers",
    "LAC": "Clippers", "LAL": "Lakers", "MEM": "Grizzlies", "MIA": "Heat",
    "MIL": "Bucks", "MIN": "Timberwolves", "NOP": "Pelicans", "NYK": "Knicks",
    "OKC": "Thunder", "ORL": "Magic", "PHI": "76ers", "PHX": "Suns",
    "POR": "Trail Blazers", "SAC": "Kings", "SAS": "Spurs", "TOR": "Raptors",
    "UTAH": "Jazz", "WAS": "Wizards",
}


def http_json(url: str, cache_name: str | None = None, max_age: int = 6 * 3600) -> dict:
    RAW.mkdir(parents=True, exist_ok=True)
    dest = RAW / cache_name if cache_name else None
    if dest and dest.exists() and (time.time() - dest.stat().st_mtime) < max_age:
        try:
            return json.loads(dest.read_text())
        except json.JSONDecodeError:
            pass
    req = urllib.request.Request(url, headers=UA)
    try:
        with urllib.request.urlopen(req, timeout=45) as response:
            payload = json.load(response)
    except urllib.error.HTTPError as error:
        raise RuntimeError(f"HTTP {error.code} for {url}") from error
    if dest:
        dest.write_text(json.dumps(payload))
    return payload


def nearest_half(avg: float) -> float:
    base = math.floor(avg)
    candidates = [c for c in (base - 0.5, base + 0.5, base + 1.5) if c > 0]
    if not candidates:
        return 0.5
    return min(candidates, key=lambda c: (abs(c - avg), c))


def parse_made(value: str) -> float:
    text = str(value or "0")
    if "-" in text:
        text = text.split("-", 1)[0]
    try:
        return float(text)
    except ValueError:
        return 0.0


def parse_minutes(value: str) -> float:
    text = str(value or "0")
    if ":" in text:
        minutes, seconds = text.split(":", 1)
        try:
            return float(minutes) + float(seconds) / 60.0
        except ValueError:
            return 0.0
    try:
        return float(text)
    except ValueError:
        return 0.0


def short_date(iso: str) -> str:
    try:
        stamp = datetime.fromisoformat(iso.replace("Z", "+00:00")).astimezone(EASTERN)
    except ValueError:
        return iso[:10]
    return stamp.strftime("%-m/%-d")


def kickoff_label(iso: str) -> str:
    stamp = datetime.fromisoformat(iso.replace("Z", "+00:00")).astimezone(EASTERN)
    return stamp.strftime("%a %-I:%M %p ET")


def date_label(iso: str) -> str:
    stamp = datetime.fromisoformat(iso.replace("Z", "+00:00")).astimezone(EASTERN)
    return stamp.strftime("%b %-d")


def slate_dates(days: int = 2) -> list[str]:
    start = datetime.now(EASTERN).date()
    return [(start + timedelta(days=offset)).strftime("%Y%m%d") for offset in range(days)]


def load_scoreboard() -> tuple[list[dict], dict]:
    events = []
    meta = {}
    for day in slate_dates(3):
        payload = http_json(
            f"https://site.api.espn.com/apis/site/v2/sports/basketball/nba/scoreboard?dates={day}",
            cache_name=f"scoreboard_{day}.json",
            max_age=1800,
        )
        meta = payload.get("season") or meta
        for event in payload.get("events") or []:
            status = ((event.get("status") or {}).get("type") or {}).get("state")
            if status == "post":
                continue
            events.append(event)
        if len(events) >= 6:
            break
    return events, meta


def team_from_competitor(comp: dict) -> dict:
    team = comp.get("team") or {}
    abbr = (team.get("abbreviation") or "").upper()
    if abbr == "UTA":
        abbr = "UTAH"
    color = "#" + (team.get("color") or "7eb6ff")
    logo = ""
    for item in team.get("logos") or []:
        logo = item.get("href") or logo
        break
    if not logo and abbr:
        slug = "utah" if abbr == "UTAH" else abbr.lower()
        logo = f"https://a.espncdn.com/i/teamlogos/nba/500/{slug}.png"
    return {
        "id": str(team.get("id") or ""),
        "abbr": abbr,
        "code": abbr,
        "name": NICKNAMES.get(abbr) or team.get("name") or team.get("displayName") or abbr,
        "logo": logo,
        "color": color,
        "home": comp.get("homeAway") == "home",
    }


def load_roster(team_id: str) -> list[dict]:
    payload = http_json(
        f"https://site.api.espn.com/apis/site/v2/sports/basketball/nba/teams/{team_id}/roster",
        cache_name=f"roster_{team_id}.json",
        max_age=12 * 3600,
    )
    athletes = payload.get("athletes") or []
    # ESPN sometimes returns a flat list, sometimes position groups with items.
    players = []
    if athletes and "items" in athletes[0]:
        for group in athletes:
            players.extend(group.get("items") or [])
    else:
        players = athletes
    return players


def load_injuries() -> dict[str, dict]:
    try:
        payload = http_json(
            "https://site.api.espn.com/apis/site/v2/sports/basketball/nba/injuries",
            cache_name="espn_injuries.json",
            max_age=3600,
        )
    except RuntimeError as error:
        print(f"injury feed skipped: {error}")
        return {}
    outs: dict[str, dict] = {}
    for team in payload.get("injuries") or []:
        for item in team.get("injuries") or []:
            status = (item.get("status") or "").strip()
            if status.lower() not in {"out", "doubtful"}:
                continue
            athlete = item.get("athlete") or {}
            player_id = ""
            for link in athlete.get("links") or []:
                match = re.search(r"/id/(\d+)", link.get("href") or "")
                if match:
                    player_id = match.group(1)
                    break
            if not player_id:
                continue
            detail = ""
            details = item.get("details") or {}
            if isinstance(details, dict):
                detail = (details.get("type") or "").strip()
            outs[player_id] = {"status": status, "detail": detail}
    print(f"espn outs/doubtful {len(outs)}")
    return outs


def load_team_profile(team_id: str, abbr: str) -> dict:
    payload = http_json(
        f"https://site.api.espn.com/apis/site/v2/sports/basketball/nba/teams/{team_id}",
        cache_name=f"team_{team_id}.json",
        max_age=12 * 3600,
    )
    team = payload.get("team") or {}
    stats = {}
    for block in (team.get("record") or {}).get("items") or []:
        if block.get("type") == "total":
            for row in block.get("stats") or []:
                stats[row.get("name")] = row.get("value")
    try:
        detail = http_json(
            f"https://site.api.espn.com/apis/site/v2/sports/basketball/nba/teams/{team_id}/statistics",
            cache_name=f"team_stats_{team_id}.json",
            max_age=12 * 3600,
        )
        for category in ((detail.get("results") or {}).get("stats") or {}).get("categories") or []:
            for row in category.get("stats") or []:
                stats[row.get("name")] = row.get("value")
    except RuntimeError as error:
        print(f"team stats skipped for {abbr}: {error}")
    ppg = float(stats.get("avgPoints") or stats.get("pointsFor") or 0)
    papg = float(stats.get("avgPointsAgainst") or 0)
    rpg = float(stats.get("avgRebounds") or 0)
    apg = float(stats.get("avgAssists") or 0)
    tpg = float(stats.get("avgThreePointFieldGoalsMade") or 0)
    stl = float(stats.get("avgSteals") or 0)
    blk = float(stats.get("avgBlocks") or 0)
    tov = float(stats.get("avgTurnovers") or 0)
    # Without opponent-split feeds, approximate "allowed" with league-inverted own rates
    # plus points against as the main defensive signal.
    return {
        "id": team_id,
        "abbr": abbr,
        "ppg": ppg,
        "papg": papg,
        "rpg_allowed": max(40.0, 88.0 - rpg),  # crude board-share stand-in
        "apg_allowed": max(20.0, 50.0 - apg * 0.35),
        "tpg_allowed": max(8.0, 26.0 - tpg * 0.2),
        "bpg_allowed": max(3.0, 10.0 - blk * 0.15),
        "tov": tov,
        "pace": ppg + papg,
        "record": next(
            (
                block.get("summary")
                for block in (team.get("record") or {}).get("items") or []
                if block.get("type") == "total"
            ),
            "",
        ),
        "homeRecord": next(
            (
                block.get("summary")
                for block in (team.get("record") or {}).get("items") or []
                if block.get("type") == "home"
            ),
            "",
        ),
        "awayRecord": next(
            (
                block.get("summary")
                for block in (team.get("record") or {}).get("items") or []
                if block.get("type") == "road"
            ),
            "",
        ),
        "color": "#" + (team.get("color") or "7eb6ff"),
        "logo": ((team.get("logos") or [{}])[0].get("href") or ""),
        "name": NICKNAMES.get(abbr) or team.get("name") or abbr,
    }


def gamelog_values(stats: list, names: list[str]) -> dict[str, float]:
    index = {name: i for i, name in enumerate(names)}

    def at(name: str) -> str:
        slot = index.get(name)
        if slot is None or slot >= len(stats):
            return "0"
        return stats[slot]

    points = parse_made(at("points"))
    rebounds = parse_made(at("totalRebounds"))
    assists = parse_made(at("assists"))
    threes = parse_made(at("threePointFieldGoalsMade-threePointFieldGoalsAttempted"))
    steals = parse_made(at("steals"))
    blocks = parse_made(at("blocks"))
    minutes = parse_minutes(at("minutes"))
    return {
        "minutes": minutes,
        "pts": points,
        "reb": rebounds,
        "ast": assists,
        "fg3m": threes,
        "stl": steals,
        "blk": blocks,
        "pra": points + rebounds + assists,
        "pr": points + rebounds,
        "pa": points + assists,
        "ra": rebounds + assists,
    }


def load_gamelog(player_id: str, season_year: int) -> list[dict]:
    cache = f"gamelog_{player_id}_{season_year}.json"
    try:
        payload = http_json(
            f"https://site.web.api.espn.com/apis/common/v3/sports/basketball/nba/athletes/{player_id}/gamelog?season={season_year}",
            cache_name=cache,
            max_age=6 * 3600,
        )
    except RuntimeError:
        try:
            payload = http_json(
                f"https://site.web.api.espn.com/apis/common/v3/sports/basketball/nba/athletes/{player_id}/gamelog",
                cache_name=cache,
                max_age=6 * 3600,
            )
        except RuntimeError as error:
            print(f"gamelog skipped {player_id}: {error}")
            return []
    names = payload.get("names") or []
    events = payload.get("events") or {}
    logs = []
    for season in payload.get("seasonTypes") or []:
        label = (season.get("displayName") or "").lower()
        if "preseason" in label:
            continue
        for category in season.get("categories") or []:
            for row in category.get("events") or []:
                event_id = str(row.get("eventId") or "")
                event = events.get(event_id) or {}
                values = gamelog_values(row.get("stats") or [], names)
                if values["minutes"] <= 0:
                    continue
                opp = ((event.get("opponent") or {}).get("abbreviation") or "").upper()
                if opp == "UTA":
                    opp = "UTAH"
                game_date = event.get("gameDate") or ""
                logs.append({
                    "week": short_date(game_date) if game_date else event_id[-4:],
                    "date": game_date[:10],
                    "opp": opp,
                    "home": event.get("atVs") == "vs",
                    "values": values,
                })
    logs.sort(key=lambda item: item.get("date") or "")
    return logs


def market_value(values: dict, market_id: str) -> float:
    return float(values.get(market_id) or 0.0)


def build_context(team_profiles: dict[str, dict], players: list[dict]) -> dict:
    league = {
        "papg": [team["papg"] for team in team_profiles.values() if team.get("papg")],
        "ppg": [team["ppg"] for team in team_profiles.values() if team.get("ppg")],
        "rpg_allowed": [team["rpg_allowed"] for team in team_profiles.values()],
        "apg_allowed": [team["apg_allowed"] for team in team_profiles.values()],
        "tpg_allowed": [team["tpg_allowed"] for team in team_profiles.values()],
        "bpg_allowed": [team["bpg_allowed"] for team in team_profiles.values()],
        "tov": [team["tov"] for team in team_profiles.values()],
        "pace": [team["pace"] for team in team_profiles.values()],
        "volume": {market["id"]: [] for market in MARKETS},
        "recent": {market["id"]: [] for market in MARKETS},
    }
    for player in players:
        for market_id, book in player.get("markets", {}).items():
            league["volume"][market_id].append(book.get("seasonAvg") or 0)
            recent_logs = book.get("logs") or []
            if recent_logs:
                tail = recent_logs[-5:]
                league["recent"][market_id].append(sum(item["value"] for item in tail) / len(tail))
    return {"teams": team_profiles, "league": league}


def main() -> None:
    events, season_meta = load_scoreboard()
    season_year = int((season_meta or {}).get("year") or datetime.now(EASTERN).year)
    # ESPN season year for 2026-27 is often 2027; gamelog filter uses display season.
    gamelog_season = season_year - 1 if season_year > datetime.now(EASTERN).year else season_year
    print(f"slate events {len(events)} season {season_year} gamelogSeason {gamelog_season}")

    team_game: dict[str, dict] = {}
    team_ids: dict[str, str] = {}
    slate_days = []
    for event in events:
        competition = (event.get("competitions") or [{}])[0]
        comps = competition.get("competitors") or []
        if len(comps) != 2:
            continue
        sides = {comp.get("homeAway"): team_from_competitor(comp) for comp in comps}
        away = sides.get("away")
        home = sides.get("home")
        if not away or not home:
            continue
        kickoff = event.get("date") or ""
        slate_days.append(datetime.fromisoformat(kickoff.replace("Z", "+00:00")).astimezone(EASTERN).date().isoformat())
        team_ids[away["abbr"]] = away["id"]
        team_ids[home["abbr"]] = home["id"]
        team_game[away["abbr"]] = {"opp": home["abbr"], "home": False, "eventId": event.get("id"), "kickoff": kickoff}
        team_game[home["abbr"]] = {"opp": away["abbr"], "home": True, "eventId": event.get("id"), "kickoff": kickoff}

    outs = load_injuries()
    team_profiles = {}
    for abbr, team_id in team_ids.items():
        team_profiles[abbr] = load_team_profile(team_id, abbr)

    roster_players = []
    for abbr, team_id in team_ids.items():
        for athlete in load_roster(team_id):
            status = ((athlete.get("status") or {}).get("type") or "").lower()
            if status and status not in {"active", ""}:
                # keep injured listed players so OUT tags still show when relevant
                pass
            position = ((athlete.get("position") or {}).get("abbreviation") or "G").upper()
            headshot = ((athlete.get("headshot") or {}).get("href") or "")
            roster_players.append({
                "id": str(athlete.get("id") or ""),
                "name": athlete.get("displayName") or athlete.get("fullName") or "Player",
                "pos": position[0] if position else "G",
                "team": abbr,
                "headshot": headshot,
            })
    roster_players = [player for player in roster_players if player["id"] and player["team"] in team_game]
    print(f"roster players on slate {len(roster_players)}")

    logs_by_id: dict[str, list[dict]] = {}
    with ThreadPoolExecutor(max_workers=12) as pool:
        futures = {
            pool.submit(load_gamelog, player["id"], gamelog_season): player["id"]
            for player in roster_players
        }
        for future in as_completed(futures):
            player_id = futures[future]
            try:
                logs_by_id[player_id] = future.result()
            except Exception as error:
                print(f"gamelog failed {player_id}: {error}")
                logs_by_id[player_id] = []

    drafted = []
    for player in roster_players:
        game = team_game[player["team"]]
        logs = logs_by_id.get(player["id"]) or []
        if len(logs) < 2:
            continue
        vacated = sum(
            1 for other in roster_players
            if other["team"] == player["team"]
            and other["id"] in outs
            and other["id"] != player["id"]
        )
        markets_out = {}
        for market in MARKETS:
            market_logs = []
            for entry in logs:
                market_logs.append({
                    "week": entry["week"],
                    "opp": entry["opp"],
                    "home": entry["home"],
                    "value": market_value(entry["values"], market["id"]),
                })
            values = [item["value"] for item in market_logs]
            average = sum(values) / len(values) if values else 0.0
            if len(market_logs) < market["min_games"] or average < market["min_avg"]:
                continue
            # Keep a bounded recent window in the published board.
            kept_logs = market_logs[-15:]
            markets_out[market["id"]] = {
                "line": nearest_half(average),
                "seasonAvg": round(average, 2),
                "qualified": True,
                "games": len(market_logs),
                "logs": kept_logs,
                "matchup": {"score": None, "label": "Pending", "summary": "", "reasons": [], "unavailable": [], "blurb": ""},
                "_volume": average,
                "_recent": sum(item["value"] for item in market_logs[-5:]) / max(1, len(market_logs[-5:])),
                "_vacated": vacated,
            }
        if not markets_out:
            continue
        drafted.append({
            "id": player["id"],
            "name": player["name"],
            "pos": player["pos"],
            "team": player["team"],
            "club": NICKNAMES.get(player["team"], ""),
            "opponent": game["opp"],
            "home": game["home"],
            "headshot": player["headshot"],
            "injury": outs.get(player["id"]),
            "markets": markets_out,
        })

    context = build_context(team_profiles, drafted)
    for player in drafted:
        for market_id, book in player["markets"].items():
            result = matchup_for(
                context,
                market_id,
                {
                    "team": player["team"],
                    "home": player["home"],
                    "volume": book.pop("_volume", book["seasonAvg"]),
                    "recent": book.pop("_recent", book["seasonAvg"]),
                    "vacated": book.pop("_vacated", 0),
                    "implied": None,
                    "total_env": None,
                },
                player["opponent"],
            )
            book["matchup"] = {
                "score": result["score"],
                "label": result["label"],
                "summary": result["summary"],
                "reasons": result["reasons"],
                "unavailable": result["unavailable"],
                "blurb": result["blurb"],
            }

    drafted.sort(key=lambda item: item["name"])
    slate_days = sorted(set(slate_days))
    payload = {
        "season": season_year,
        "week": slate_days[0][5:].replace("-", "/") if slate_days else "—",
        "throughWeek": "season",
        "slateStart": slate_days[0] if slate_days else "",
        "slateEnd": slate_days[-1] if slate_days else "",
        "generatedAt": datetime.now(EASTERN).strftime("%Y-%m-%dT%H:%M:%S%z"),
        "source": "ESPN scoreboard, rosters, and gamelogs",
        "matchupModel": {"version": 1, "weights": "scripts/matchup_engine.py", "omitted": OMITTED},
        "markets": [{"id": market["id"], "label": market["label"], "unit": market["unit"]} for market in MARKETS],
        "players": drafted,
    }
    attach(payload)
    for player in payload["players"]:
        player["markets"] = {
            market_id: market
            for market_id, market in player["markets"].items()
            if market.pop("qualified", True) or market.get("sportsbook")
        }
    payload["players"] = [player for player in payload["players"] if player["markets"]]
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(payload, separators=(",", ":")))
    counts = {
        market["id"]: sum(1 for player in payload["players"] if market["id"] in player["markets"])
        for market in MARKETS
    }
    print(f"players {len(payload['players'])} counts {counts}")
    print(f"wrote {OUT}")

    # Keep team profiles for slate builder.
    (RAW / "team_profiles.json").write_text(json.dumps(team_profiles))
    (RAW / "slate_events.json").write_text(json.dumps(events))


if __name__ == "__main__":
    main()
