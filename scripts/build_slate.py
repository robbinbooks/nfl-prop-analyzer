#!/usr/bin/env python3
"""Build the Smart Money slate from ESPN team cards and optional odds/Playbook."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from playbook import apply_public, public_slate

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "raw"
OUT = ROOT / "web" / "data" / "slate.json"
EASTERN = ZoneInfo("America/New_York")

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


def kickoff_parts(iso: str) -> tuple[str, str]:
    stamp = datetime.fromisoformat(iso.replace("Z", "+00:00")).astimezone(EASTERN)
    return stamp.strftime("%a %-I:%M %p ET"), stamp.strftime("%b %-d")


def rank_map(values: dict[str, float], higher_better: bool) -> dict[str, int]:
    ordered = sorted(values, key=lambda team: values[team], reverse=higher_better)
    ranks = {}
    index = 0
    while index < len(ordered):
        end = index
        while end + 1 < len(ordered) and values[ordered[end + 1]] == values[ordered[index]]:
            end += 1
        for cursor in range(index, end + 1):
            ranks[ordered[cursor]] = index + 1
        index = end + 1
    return ranks


def empty_market() -> dict:
    return {
        "moneyline": {"draftkings": None, "fanduel": None, "open": None},
        "spread": {
            "draftkings": None, "draftkingsOdds": None,
            "fanduel": None, "fanduelOdds": None,
            "open": None, "openOdds": None,
        },
    }


def team_card(abbr: str, profiles: dict) -> dict:
    profile = profiles.get(abbr) or {}
    return {
        "abbr": abbr if abbr != "UTAH" else "UTA",
        "code": abbr,
        "name": profile.get("name") or NICKNAMES.get(abbr, abbr),
        "logo": profile.get("logo") or f"https://a.espncdn.com/i/teamlogos/nba/500/{'utah' if abbr == 'UTAH' else abbr.lower()}.png",
        "qb": "",
        "record": profile.get("record") or "—",
        "homeRecord": profile.get("homeRecord") or "—",
        "awayRecord": profile.get("awayRecord") or "—",
        "ppg": round(float(profile.get("ppg") or 0), 1),
        "papg": round(float(profile.get("papg") or 0), 1),
        "ats": "—",
        "overs": 0,
        "unders": 0,
        "recent": [],
        "injuries": [],
        "ranks": {"offense": None, "defense": None},
        "teams": 30,
        "color": profile.get("color") or "#7eb6ff",
    }


def attach_sgo_odds(cards: list[dict]) -> str:
    events_path = RAW / "sgo_events.json"
    if not events_path.exists():
        return "DraftKings"
    try:
        cached = json.loads(events_path.read_text())
    except json.JSONDecodeError:
        return "DraftKings"
    events = cached.get("events") or []
    book = "draftkings"
    for card in cards:
        away = card["away"]["code"]
        home = card["home"]["code"]
        matched = None
        for event in events:
            teams = event.get("teams") or {}
            names = []
            for side in ("away", "home"):
                short = ((teams.get(side) or {}).get("names") or {}).get("short") or ""
                names.append(short.upper().replace("UTA", "UTAH"))
            if set(names) == {away, home}:
                matched = event
                break
        if not matched:
            continue
        odds = matched.get("odds") or {}
        # Best-effort: leave nulls if shape differs; props attach is the primary odds path.
        for odd in odds.values():
            if odd.get("periodID") != "game":
                continue
            entity = odd.get("statEntityID")
            bookmaker = (odd.get("byBookmaker") or {}).get(book) or {}
            if not bookmaker.get("available", True):
                continue
            price = bookmaker.get("odds") or odd.get("bookOdds")
            if entity in {"home", "away"} and odd.get("statID") == "points" and odd.get("betTypeID") == "ml":
                side = "homeMarket" if entity == "home" else "awayMarket"
                card[side]["moneyline"]["draftkings"] = price
            if entity == "all" and odd.get("statID") == "points" and odd.get("betTypeID") == "ou":
                total = bookmaker.get("overUnder") or odd.get("bookOverUnder")
                if total not in (None, "") and odd.get("sideID") == "over":
                    card["total"]["line"] = float(total)
                    card["total"]["over"]["draftkings"] = price
                if total not in (None, "") and odd.get("sideID") == "under":
                    card["total"]["under"]["draftkings"] = price
    return "DraftKings"


def main() -> None:
    events = json.loads((RAW / "slate_events.json").read_text()) if (RAW / "slate_events.json").exists() else []
    profiles = json.loads((RAW / "team_profiles.json").read_text()) if (RAW / "team_profiles.json").exists() else {}
    if not events:
        raise SystemExit("Run scripts/build_board.py first so slate_events.json exists.")

    offense = {abbr: float(profile.get("ppg") or 0) for abbr, profile in profiles.items()}
    defense = {abbr: float(profile.get("papg") or 0) for abbr, profile in profiles.items()}
    # Lower points against is better defense.
    offense_rank = rank_map(offense, True)
    defense_rank = rank_map({abbr: -value for abbr, value in defense.items()}, True)

    cards = []
    for event in events:
        competition = (event.get("competitions") or [{}])[0]
        comps = competition.get("competitors") or []
        sides = {}
        for comp in comps:
            team = comp.get("team") or {}
            abbr = (team.get("abbreviation") or "").upper()
            if abbr == "UTA":
                abbr = "UTAH"
            sides[comp.get("homeAway")] = abbr
        away_abbr = sides.get("away")
        home_abbr = sides.get("home")
        if not away_abbr or not home_abbr:
            continue
        kickoff, date = kickoff_parts(event.get("date") or datetime.now(EASTERN).isoformat())
        venue = ((competition.get("venue") or {}).get("fullName")) or "Arena"
        city = (((competition.get("venue") or {}).get("address") or {}).get("city")) or ""
        away = team_card(away_abbr, profiles)
        home = team_card(home_abbr, profiles)
        away["ranks"] = {"offense": offense_rank.get(away_abbr), "defense": defense_rank.get(away_abbr)}
        home["ranks"] = {"offense": offense_rank.get(home_abbr), "defense": defense_rank.get(home_abbr)}
        cards.append({
            "id": event.get("id") or f"{away_abbr}_{home_abbr}",
            "kickoff": kickoff,
            "date": date,
            "stadium": venue,
            "city": city,
            "roof": "indoors",
            "indoors": True,
            "weather": None,
            "away": away,
            "home": home,
            "implied": {"away": None, "home": None, "openAway": None, "openHome": None},
            "money": None,
            "tickets": None,
            "total": {
                "line": None, "fanduelLine": None, "open": None,
                "over": {"draftkings": None, "fanduel": None, "open": None},
                "under": {"draftkings": None, "fanduel": None, "open": None},
            },
            "awayMarket": empty_market(),
            "homeMarket": empty_market(),
            "signals": [],
            "final": {"away": None, "home": None},
        })

    book = attach_sgo_odds(cards)
    handle = apply_public(cards, public_slate())
    board = {}
    board_path = ROOT / "web" / "data" / "board.json"
    if board_path.exists():
        board = json.loads(board_path.read_text())

    payload = {
        "season": board.get("season") or datetime.now(EASTERN).year,
        "week": board.get("week") or "slate",
        "throughWeek": board.get("throughWeek") or "season",
        "generatedAt": datetime.now(EASTERN).strftime("%Y-%m-%dT%H:%M:%S%z"),
        "book": book,
        "handleAvailable": bool(handle),
        "games": cards,
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(payload, separators=(",", ":")))
    print(f"wrote {OUT} games {len(cards)} handle {handle}")


if __name__ == "__main__":
    main()
