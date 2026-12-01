"""Attach one sportsbook's NBA player props to the board.

DraftKings is the line for every card. FanDuel is used only when DraftKings
has no props in the feed. Novig is requested too, and used only if both of
those books are empty. The free SportsGameOdds plan includes DraftKings and
FanDuel. One slate pull is cached for the Eastern calendar day.

Without an API key, optional mock fixtures in data/raw/mock_lines.json can
tag a few cards so the UI still shows book prices locally.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import unicodedata
import urllib.parse
from collections import defaultdict
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
CACHE = ROOT / "data" / "raw" / "sgo_events.json"
MOCK = ROOT / "data" / "raw" / "mock_lines.json"
MOCK_FIXTURE = ROOT / "data" / "fixtures" / "mock_lines.json"
KEY_FILE = ROOT / "data" / "sgo_api_key"
EASTERN = ZoneInfo("America/New_York")

BOOKS = (
    ("draftkings", "DraftKings"),
    ("fanduel", "FanDuel"),
    ("novig", "Novig"),
)

OU_STATS = {
    "points": "pts",
    "rebounds": "reb",
    "assists": "ast",
    "threePointersMade": "fg3m",
    "threes": "fg3m",
    "steals": "stl",
    "blocks": "blk",
    "pointsReboundsAssists": "pra",
    "pointsRebounds": "pr",
    "pointsAssists": "pa",
    "reboundsAssists": "ra",
}

TEAM_ALIAS = {
    "BRK": "BKN", "BRO": "BKN", "NJN": "BKN",
    "CHO": "CHA", "CHH": "CHA",
    "PHO": "PHX", "PHX": "PHX",
    "SAN": "SAS", "SA": "SAS",
    "GS": "GSW", "GOL": "GSW",
    "NO": "NOP", "NOH": "NOP", "NOR": "NOP",
    "NY": "NYK", "NYK": "NYK",
    "UTA": "UTAH", "UTH": "UTAH",
    "WSH": "WAS", "WFT": "WAS",
}

NICKNAMES = {
    "HAWKS": "ATL", "CELTICS": "BOS", "NETS": "BKN", "HORNETS": "CHA",
    "BULLS": "CHI", "CAVALIERS": "CLE", "MAVERICKS": "DAL", "NUGGETS": "DEN",
    "PISTONS": "DET", "WARRIORS": "GSW", "ROCKETS": "HOU", "PACERS": "IND",
    "CLIPPERS": "LAC", "LAKERS": "LAL", "GRIZZLIES": "MEM", "HEAT": "MIA",
    "BUCKS": "MIL", "TIMBERWOLVES": "MIN", "PELICANS": "NOP", "KNICKS": "NYK",
    "THUNDER": "OKC", "MAGIC": "ORL", "76ERS": "PHI", "SIXERS": "PHI",
    "SUNS": "PHX", "BLAZERS": "POR", "TRAIL BLAZERS": "POR", "KINGS": "SAC",
    "SPURS": "SAS", "RAPTORS": "TOR", "JAZZ": "UTAH", "WIZARDS": "WAS",
}

SUFFIXES = {"JR", "SR", "II", "III", "IV", "V"}
ABBRS = set(NICKNAMES.values()) | {"UTA"}


def load_key() -> str:
    env = os.environ.get("SPORTSGAMEODDS_API_KEY", "").strip()
    if env:
        return env
    if KEY_FILE.exists():
        return KEY_FILE.read_text().strip()
    return ""


def name_key(value: str) -> str:
    text = unicodedata.normalize("NFKD", value)
    text = "".join(char for char in text if not unicodedata.combining(char))
    text = text.upper().replace(".", " ").replace("'", "").replace("-", " ")
    text = re.sub(r"[^A-Z0-9 ]", " ", text)
    parts = [part for part in text.split() if part and part not in SUFFIXES]
    compact: list[str] = []
    letters = ""
    for part in parts:
        if len(part) == 1:
            letters += part
            continue
        if letters:
            compact.append(letters)
            letters = ""
        compact.append(part)
    if letters:
        compact.append(letters)
    return " ".join(compact)


def player_id_key(player_id: str) -> str:
    base = re.sub(r"_\d+_[A-Z0-9]+$", "", player_id)
    return name_key(base.replace("_", " "))


def team_abbr(side: dict) -> str:
    names = side.get("names") or {}
    short = (names.get("short") or "").upper()
    if short in ABBRS:
        return "UTAH" if short == "UTA" else short
    if short in TEAM_ALIAS:
        return TEAM_ALIAS[short]
    medium = (names.get("medium") or "").upper()
    long_name = (names.get("long") or "").upper()
    for nickname, abbr in NICKNAMES.items():
        if nickname in medium or nickname in long_name or nickname in short:
            return abbr
    return TEAM_ALIAS.get(short, short)


def today() -> str:
    return datetime.now(EASTERN).date().isoformat()


def fetch_events(api_key: str, slate_start: str, slate_end: str) -> list[dict]:
    if CACHE.exists():
        cached = json.loads(CACHE.read_text())
        if cached.get("fetchedOn") == today() and cached.get("events"):
            print(f"using SportsGameOdds cache from {cached['fetchedOn']}")
            return cached["events"]

    start = datetime.fromisoformat(slate_start).replace(tzinfo=EASTERN) - timedelta(hours=6)
    end = datetime.fromisoformat(slate_end).replace(tzinfo=EASTERN) + timedelta(days=1)
    books = ",".join(book_id for book_id, _label in BOOKS)
    events = request_events(api_key, books, start, end)
    CACHE.parent.mkdir(parents=True, exist_ok=True)
    CACHE.write_text(json.dumps({"fetchedOn": today(), "events": events}))
    print(f"fetched {len(events)} NBA events")
    return events


def request_events(api_key: str, books: str, start: datetime, end: datetime) -> list[dict]:
    events: list[dict] = []
    cursor = ""
    while True:
        params = {
            "leagueID": "NBA",
            "oddsAvailable": "true",
            "finalized": "false",
            "includeAltLines": "false",
            "bookmakerID": books,
            "startsAfter": start.isoformat(),
            "startsBefore": end.isoformat(),
            "limit": "20",
        }
        if cursor:
            params["cursor"] = cursor
        url = "https://api.sportsgameodds.com/v2/events?" + urllib.parse.urlencode(params)
        result = subprocess.run(
            ["curl", "-sS", "-w", "\n%{http_code}", "-H", f"x-api-key: {api_key}", url],
            capture_output=True,
            text=True,
            timeout=90,
            check=False,
        )
        if result.returncode != 0:
            raise RuntimeError(result.stderr.strip() or "SportsGameOdds request failed")
        body, _, status = result.stdout.rpartition("\n")
        if status not in {"200", "201"}:
            if "novig" in books and status in {"400", "403"}:
                print("Novig is not on this key. Retrying DraftKings and FanDuel.")
                return request_events(api_key, "draftkings,fanduel", start, end)
            raise RuntimeError(f"SportsGameOdds HTTP {status}: {body[:500]}")
        payload = json.loads(body)
        events.extend(payload.get("data") or [])
        cursor = payload.get("nextCursor") or ""
        if not cursor:
            return events


def quote_for(odd: dict, book_id: str) -> dict | None:
    posted = (odd.get("byBookmaker") or {}).get(book_id) or {}
    if not posted.get("available", True):
        return None
    odds = posted.get("odds") or odd.get("bookOdds")
    if not odds:
        return None
    raw = posted.get("overUnder") or odd.get("bookOverUnder")
    if raw in (None, ""):
        return None
    return {
        "line": float(raw),
        "odds": str(odds),
        "updatedAt": posted.get("lastUpdatedAt") or "",
    }


def relevant(odd: dict) -> str | None:
    if odd.get("periodID") != "game":
        return None
    entity = odd.get("statEntityID") or ""
    if entity in {"", "all", "home", "away"}:
        return None
    stat = odd.get("statID")
    side = odd.get("sideID")
    if stat in OU_STATS and side == "over":
        return OU_STATS[stat]
    return None


def index_players(players: list[dict]) -> tuple[dict, dict]:
    by_team: dict[tuple[str, str], list[dict]] = defaultdict(list)
    by_name: dict[str, list[dict]] = defaultdict(list)
    for player in players:
        key = name_key(player["name"])
        by_team[(player["team"], key)].append(player)
        by_name[key].append(player)
    return by_team, by_name


def match_player(player_id: str, teams: set[str], by_team: dict, by_name: dict) -> dict | None:
    key = player_id_key(player_id)
    on_slate = []
    for team in teams:
        on_slate.extend(by_team.get((team, key), []))
    if len(on_slate) == 1:
        return on_slate[0]
    named = by_name.get(key, [])
    if len(named) == 1:
        return named[0]
    return None


def choose_book(events: list[dict]) -> tuple[str, str]:
    counts = {book_id: 0 for book_id, _label in BOOKS}
    for event in events:
        for odd in (event.get("odds") or {}).values():
            market = relevant(odd)
            if not market:
                continue
            for book_id, _label in BOOKS:
                if quote_for(odd, book_id):
                    counts[book_id] += 1
    for book_id, label in BOOKS:
        if counts[book_id]:
            print("book coverage " + ", ".join(f"{name}={count}" for name, count in counts.items()))
            return book_id, label
    print("book coverage " + ", ".join(f"{name}={count}" for name, count in counts.items()))
    return "", ""


def attach_mock(payload: dict) -> dict:
    source = MOCK if MOCK.exists() else MOCK_FIXTURE if MOCK_FIXTURE.exists() else None
    if source is None:
        payload["lines"] = {"label": None, "matched": 0, "mode": "season-average"}
        return payload
    fixtures = json.loads(source.read_text())
    by_id = {player["id"]: player for player in payload["players"]}
    matched = 0
    label = fixtures.get("label") or "Mock DraftKings"
    for row in fixtures.get("lines") or []:
        player = by_id.get(str(row.get("playerId") or ""))
        market_id = row.get("market")
        if not player or not market_id or market_id not in player["markets"]:
            continue
        market = player["markets"][market_id]
        line = float(row["line"])
        market["line"] = line
        market["sportsbook"] = {
            "book": "mock",
            "label": label,
            "line": line,
            "odds": str(row.get("odds") or "-110"),
            "updatedAt": today(),
        }
        matched += 1
    payload["lines"] = {
        "book": "mock",
        "label": label,
        "fetchedOn": today(),
        "matched": matched,
        "mode": "mock",
    }
    print(f"attached {matched} mock lines")
    return payload


def attach(payload: dict) -> dict:
    api_key = load_key()
    if not api_key:
        print("No SportsGameOdds key. Put it in data/sgo_api_key or SPORTSGAMEODDS_API_KEY.")
        return attach_mock(payload)

    try:
        events = fetch_events(api_key, payload["slateStart"], payload["slateEnd"])
    except Exception as error:
        print(f"SportsGameOdds failed ({error}); falling back to mock/season average")
        return attach_mock(payload)

    book_id, label = choose_book(events)
    by_team, by_name = index_players(payload["players"])
    matched = 0
    if book_id:
        for event in events:
            teams = {
                team_abbr(event.get("teams", {}).get(side, {}))
                for side in ("home", "away")
            }
            for odd in (event.get("odds") or {}).values():
                market_id = relevant(odd)
                if not market_id:
                    continue
                quote = quote_for(odd, book_id)
                if not quote:
                    continue
                player = match_player(odd.get("playerID") or odd.get("statEntityID") or "", teams, by_team, by_name)
                if not player or market_id not in player["markets"]:
                    continue
                market = player["markets"][market_id]
                market["line"] = quote["line"]
                market["sportsbook"] = {
                    "book": book_id,
                    "label": label,
                    "line": quote["line"],
                    "odds": quote["odds"],
                    "updatedAt": quote["updatedAt"],
                }
                matched += 1

    payload["lines"] = {
        "book": book_id or None,
        "label": label or None,
        "fetchedOn": today(),
        "matched": matched,
        "mode": "live" if matched else "season-average",
    }
    if label:
        payload["source"] = (
            f"ESPN scoreboard, rosters, and gamelogs; {label} lines via SportsGameOdds"
        )
    print(f"attached {matched} {label or 'sportsbook'} lines")
    if matched == 0:
        return attach_mock(payload)
    return payload


def _self_test() -> None:
    players = [{
        "id": "1",
        "name": "Jayson Tatum",
        "team": "BOS",
        "markets": {"pts": {"line": 27.5, "seasonAvg": 27}},
    }]
    by_team, by_name = index_players(players)
    assert match_player("JAYSON_TATUM_1_NBA", {"BOS", "NYK"}, by_team, by_name)["id"] == "1"
    odd = {
        "statID": "points",
        "statEntityID": "JAYSON_TATUM_1_NBA",
        "playerID": "JAYSON_TATUM_1_NBA",
        "periodID": "game",
        "betTypeID": "ou",
        "sideID": "over",
        "bookOverUnder": "28.5",
        "byBookmaker": {"draftkings": {"available": True, "odds": "-115", "overUnder": "28.5"}},
    }
    assert relevant(odd) == "pts"
    assert quote_for(odd, "draftkings")["line"] == 28.5
    assert team_abbr({"names": {"short": "GS", "medium": "Warriors"}}) == "GSW"
    print("attach_lines self-test ok")


if __name__ == "__main__":
    _self_test()
