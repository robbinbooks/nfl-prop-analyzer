# NBA Prop Analyzer

NBA twin of [robbinbooks/nfl-prop-analyzer](https://github.com/robbinbooks/nfl-prop-analyzer): a static prop board plus Smart Money slate.

## What it does

- Loads tonight’s (and near-term) NBA games and rostered players from ESPN
- Builds prop markets: PTS, REB, AST, 3PM, STL, BLK, PRA, Pts+Reb, Pts+Ast, Reb+Ast
- Starts each line at season average (half-point), then attaches sportsbook lines when keyed
- Shows hit rate, over/under streak, and a 0–100 matchup score
- Smart Money view for game cards, ranks, optional public splits

## Run locally

```bash
python3 scripts/build_board.py
python3 scripts/build_slate.py
cd web && python3 -m http.server 8000
```

Open [http://127.0.0.1:8000](http://127.0.0.1:8000).

Self-checks:

```bash
python3 scripts/attach_lines.py
```

## Secrets

Do not commit keys. Prefer GitHub Actions secrets or local gitignored files:

| Secret / file | Purpose | Without it |
| --- | --- | --- |
| `SPORTSGAMEODDS_API_KEY` or `data/sgo_api_key` | Live DraftKings/FanDuel props | Season-average lines; optional `data/raw/mock_lines.json` |
| `PLAYBOOK_API_KEY` or `data/playbook_api_key` | Public money splits + injury overlay | ESPN injuries only; Smart Money splits empty |

## Layout

- `web/` — static UI (`index.html`, `app.js`, `smart.js`, `styles.css`, `data/*.json`)
- `scripts/build_board.py` — ESPN slate + gamelogs → `web/data/board.json`
- `scripts/build_slate.py` — Smart Money cards → `web/data/slate.json`
- `scripts/attach_lines.py` — SportsGameOdds (`leagueID=NBA`) or mock fixtures
- `scripts/matchup_engine.py` — market matchup score
- `scripts/playbook.py` — Playbook splits (`league=NBA`)
- `.github/workflows/daily.yml` — scheduled rebuild + GitHub Pages

## Notes

- Matchup weights are unvalidated starting points (same honesty as the NFL board).
- This is a research view, not a sportsbook.
