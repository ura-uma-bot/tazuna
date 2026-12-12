"""Tournament scoring, fully driven by files that live only on the server (never in git):

  state/rules.toml       the tournament's rules: name, points, crowns, epithets, relation groups
  state/tournament.toml  teams, race results and penalties (entered by the admin)

See rules.example.toml / tournament.example.toml. Both are read on every call, so edits
apply without a restart.
"""
import math
import tomllib
from pathlib import Path

STATE = Path(__file__).resolve().parent.parent / "state"
RULES_FILE = STATE / "rules.toml"
TOURNAMENT_FILE = STATE / "tournament.toml"


def _read(path: Path) -> dict | None:
    if not path.exists():
        return None
    with open(path, "rb") as f:
        return tomllib.load(f)


def load() -> dict | None:
    return _read(TOURNAMENT_FILE)


def rules() -> dict:
    return _read(RULES_FILE) or {}


def title(default: str = "") -> str:
    """Tournament name, only once it has been announced."""
    t = rules().get("tournament", {})
    return t.get("name", default) if t.get("announced") else default


GRADES = ["S", "A", "B", "C", "D", "E", "F", "G"]


def relation_bonus(chars: list[str], groups: list[list[str]], per_pair: int) -> int:
    unique = sorted(set(chars))
    total = 0
    for i, a in enumerate(unique):
        for b in unique[i + 1:]:
            if any(a in g and b in g for g in groups):  # a pair counts once
                total += per_pair
    return total


def compute(t: dict) -> dict:
    """Return {"teams": [...sorted], "umas": [...sorted personal]}."""
    r = rules()
    sc = r.get("scoring", {})
    win, lose, reduced = sc.get("win", 3), sc.get("lose", -1), sc.get("reduced_win", 1)
    race_win = sc.get("race_win", {})
    crowns = {c["name"]: set(c["races"]) for c in r.get("crown", [])}
    crown_bonus = r.get("crown_bonus", 0)
    crown_once = r.get("crown_once_per_team", True)
    epithets = {k: set(v) for k, v in r.get("epithet", {}).items()}
    per_race = r.get("epithet_points_per_race", 1)
    groups = [g["umas"] for g in r.get("relation", [])]
    per_pair = r.get("relation_points", 1)
    need_long = (r.get("final_min_long") or "").upper() or None  # e.g. "B": finale only for Long >= B

    teams = {tm["id"]: {"id": tm["id"], "name": tm.get("name", tm["id"]), "points": 0,
                        "race": 0, "bonus": [], "umas": tm["umas"], "fans": tm.get("fans", []),
                        "long": [a.upper() for a in tm.get("long", [])]}
             for tm in t.get("team", [])}
    personal, wins = {}, {}
    for tid, tm in teams.items():
        rb = relation_bonus(tm["umas"], groups, per_pair)
        if rb:
            tm["points"] += rb
            tm["bonus"].append(f"Relations +{rb}")
        for slot in range(1, len(tm["umas"]) + 1):
            personal[(tid, slot)] = 0
            wins[(tid, slot)] = set()

    def ref(s: str):
        tid, slot = s.split("/")
        return tid, int(slot)

    for race in t.get("race", []):
        name = race["name"]
        rooms = [[ref(x) for x in room] for room in race.get("rooms", [])]
        if not rooms or not any(rooms):
            continue
        winner = rooms[race.get("winner_room", 1) - 1][0]
        deep = set()
        for room in rooms:
            cut = math.ceil(len(room) / 2)
            deep |= {u for pos, u in enumerate(room, 1) if pos > cut}
        entrants = {u for room in rooms for u in room}
        value = race_win.get(name, win)
        mates_deep = any(u in deep for u in entrants if u[0] == winner[0] and u != winner)
        got = reduced if mates_deep else value
        for tid in {u[0] for u in entrants}:
            pts = got if winner[0] == tid else lose
            teams[tid]["points"] += pts
            teams[tid]["race"] += pts
        for u in entrants:
            if u == winner:
                personal[u] += got
                wins[u].add(name)
            else:
                personal[u] += lose

    for tid, tm in teams.items():
        crowned = False
        for slot, char in enumerate(tm["umas"], 1):
            won = wins[(tid, slot)]
            for cname, races in crowns.items():
                if races <= won and crown_bonus and not (crown_once and crowned):
                    crowned = True
                    tm["points"] += crown_bonus
                    tm["bonus"].append(f"{cname} +{crown_bonus}")
            need = epithets.get(char)
            if need and need <= won:
                tm["points"] += per_race * len(need)
                tm["bonus"].append(f"Epithet {char} +{per_race * len(need)}")
    for p in t.get("penalty", []):
        teams[p["team"]]["points"] += p["points"]
        teams[p["team"]]["bonus"].append(f"{p.get('reason', 'Penalty')} {p['points']:+d}")

    umas = []
    for (tid, slot), pts in personal.items():
        tm = teams[tid]
        fans = tm["fans"][slot - 1] if len(tm["fans"]) >= slot else 0
        apt = tm["long"][slot - 1] if len(tm["long"]) >= slot else None
        eligible = not need_long or apt is None or GRADES.index(apt) <= GRADES.index(need_long)
        umas.append({"team": tm["name"], "uma": tm["umas"][slot - 1], "points": pts, "fans": fans,
                     "eligible": eligible})
    umas.sort(key=lambda u: (-u["points"], -u["fans"]))
    return {"teams": sorted(teams.values(), key=lambda x: -x["points"]), "umas": umas}
