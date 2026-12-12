# Tazuna

Discord bot for an Uma Musume club: lookups (cached from GameTora, Global + JP) and
club tournament tools. All replies use Discord Components V2; images are linked from
GitHub Pages (`assets/`), so the bot server uploads almost nothing.

## Commands
| Command | |
|---|---|
| `/uma` | Outfit info: aptitude, stats per star, growth, skills |
| `/card` | Support card: effects per LB, unique effect, hint/event skills |
| `/skill` | Skill: effect, cost, tags, sources, raw conditions |
| `/compare cards` / `/compare umas` | 2–3 side by side |
| `/race` | Search races by name, distance, terrain, track, grade |
| `/deck` | Tournament deck panel (Deck 1–3): set Uma, add/remove cards, SSR points per deck, share |
| `/standings` | Tournament standings |

All lookup commands take `server: Global | JP` (default Global).

## Update data (on a workstation)
```
python3 scraper/update.py     # downloads only what changed
git add data assets && git commit -m "Update data" && git push
```
Then on the server: `cd ~/workspace/tazuna && git pull && sudo systemctl restart app`.

## Tournament files (server only, never committed)
- `state/rules.toml` — the tournament's rules (name, points, crowns, epithets, relation groups).
  Start from `rules.example.toml`. The name is shown only when `announced = true`.
- `state/tournament.toml` — teams, race results, penalties. Start from `tournament.example.toml`.
Both are read on every call, no restart needed.

## Server env (`~/workspace/.env`)
```
DISCORD_TOKEN=...
GUILD_ID=...        # optional: sync commands instantly to one server
POST_OWNERS=...     # optional: Discord user IDs allowed to use /post (default: anyone with Manage Server)
POST_TZ=7           # optional: time zone (hours from UTC) for /post at:22:00
```

## Data sources & credits
- Game data and images: [GameTora](https://gametora.com) (cached, refreshed only when their manifest changes).
- Training events (every outfit and support card, JP and Global): GameTora card pages. Event names are
  English once GameTora has translated them; rewards are rendered in English with Global skill names.
  New cards are fetched daily, everything is refreshed weekly (`scraper/update.py --full-events`).
