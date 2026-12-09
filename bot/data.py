"""Loads the cleaned GameTora cache (data/) and offers lookup/search helpers."""
import difflib
import json
import os
import re
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
ASSETS = ROOT / "assets"
ASSET_BASE = os.environ.get("ASSET_BASE", "https://raw.githubusercontent.com/ura-uma-bot/tazuna/main/assets").rstrip("/")
SERVERS = ("global", "jp")


def asset(path: str) -> str | None:
    """Public URL of an image, or None if we know it does not exist."""
    local = ASSETS / path
    if local.with_suffix(".missing").exists():
        return None
    if ASSETS.exists() and any(ASSETS.iterdir()) and not local.exists():
        return None
    return f"{ASSET_BASE}/{path}"


def norm(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.lower())


class ServerData:
    def __init__(self, server: str):
        d = DATA / server
        load = lambda n: json.loads((d / f"{n}.json").read_text(encoding="utf-8"))
        self.server = server
        self.skills = {s["id"]: s for s in load("skills")}
        self.supports = {c["id"]: c for c in load("supports")}
        self.outfits = {o["id"]: o for o in load("outfits")}
        self.races = load("races")

    # ---- labels used in autocomplete and pickers
    @staticmethod
    def outfit_label(o: dict) -> str:
        return f"{o['name']} {o['title']} · {o.get('version', 'Original')} {'★' * o['rarity']}"

    @staticmethod
    def support_label(c: dict) -> str:
        return f"{c['name']} {c['title']} ({c['rarity']} {c['type'].title()})"


class Store:
    def __init__(self):
        self.reload()

    def reload(self):
        self.servers = {s: ServerData(s) for s in SERVERS}
        self.effects = json.loads((DATA / "support_effects.json").read_text(encoding="utf-8"))
        self.meta = json.loads((DATA / "meta.json").read_text(encoding="utf-8"))
        self.characters = json.loads((DATA / "characters.json").read_text(encoding="utf-8"))
        ev = DATA / "events"
        load = lambda n: json.loads((ev / f"{n}.json").read_text(encoding="utf-8")) if (ev / f"{n}.json").exists() else {}
        chars, sups = load("characters"), load("supports")
        # events shared by most characters (race results, summer camp...) are noise
        common = Counter(k for e in chars.values() for k in e)
        generic = {k for k, n in common.items() if n > len(chars) / 3}
        self.events_chars = {norm(k): {n: c for n, c in v.items() if n not in generic} for k, v in chars.items()}
        self.events_supports = {norm(k): v for k, v in sups.items()}

    def __getitem__(self, server: str) -> ServerData:
        return self.servers[server]


def search(items: dict, label, query: str, limit: int = 25) -> list:
    """Return (id, label) pairs best matching query: substring first, then fuzzy."""
    q = query.lower().strip()
    rows = [(i, label(x)) for i, x in items.items()]
    if not q:
        return sorted(rows, key=lambda r: r[1])[:limit]
    words = q.split()
    hits = [r for r in rows if all(w in r[1].lower() for w in words)]
    hits.sort(key=lambda r: (not r[1].lower().startswith(q), len(r[1]), r[1]))
    if len(hits) < limit:
        names = {r[1].lower(): r for r in rows}
        for m in difflib.get_close_matches(q, list(names), n=limit, cutoff=0.5):
            if names[m] not in hits:
                hits.append(names[m])
    return hits[:limit]
