#!/usr/bin/env python3
"""Download GameTora data + images, clean them into data/{global,jp}/*.json and assets/.

Run on a workstation (not the bot server): it downloads images, which are then
pushed to GitHub Pages. Only files whose manifest hash changed are re-downloaded,
and images that already exist are skipped.

    python3 scraper/update.py            # data + images
    python3 scraper/update.py --no-images
"""
import argparse
import json
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RAW = ROOT / "scraper" / ".raw"
DATA = ROOT / "data"
ASSETS = ROOT / "assets"
BASE = "https://gametora.com"
UA = "tazuna-discord-bot (club tournament bot; caches data, low request rate)"
DATASETS = ["skills", "support-cards", "character-cards", "characters",
            "races", "support_effects", "ura-objectives"]
DELAY = 0.35  # seconds between image requests
# Training events (Global, English) from steve1316/uma-android-automation, GPL-3.0.
EVENTS_SRC = "https://raw.githubusercontent.com/steve1316/uma-android-automation/HEAD/src/data"


def http_get(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.read()


def load_raw() -> dict:
    RAW.mkdir(parents=True, exist_ok=True)
    manifest = json.loads(http_get(f"{BASE}/data/manifests/umamusume.json"))
    hashes_file = RAW / "hashes.json"
    old = json.loads(hashes_file.read_text()) if hashes_file.exists() else {}
    raw = {}
    for name in DATASETS:
        h = manifest[name]
        path = RAW / f"{name}.json"
        if old.get(name) != h or not path.exists():
            print(f"  downloading {name} ({h})")
            path.write_bytes(http_get(f"{BASE}/data/umamusume/{name}.{h}.json"))
        raw[name] = json.loads(path.read_text(encoding="utf-8"))
    hashes_file.write_text(json.dumps({n: manifest[n] for n in DATASETS}, indent=1))
    return raw


# ---------------------------------------------------------------- skills
SKILL_TAGS = {
    "run": "Front Runner", "ldr": "Pace Chaser", "btw": "Late Surger", "cha": "End Closer",
    "sho": "Sprint", "mil": "Mile", "med": "Medium", "lng": "Long",
    "tur": "Turf", "dir": "Dirt", "cor": "Corner", "str": "Straight", "slo": "Slope",
    "f_c": "Final Corner", "f_s": "Final Straight", "dbf": "Debuff",
    "l_0": "Early-Race", "l_1": "Mid-Race", "l_2": "Late-Race", "l_3": "Last Spurt",
    "nac": "No Condition",
}
SKILL_RARITY = {1: "Normal", 2: "Gold", 3: "Unique", 4: "Unique", 5: "Unique", 6: "Evolved"}
# effect type -> (label, divisor, unit)
SKILL_EFFECTS = {
    1: ("Speed", 10000, ""), 2: ("Stamina", 10000, ""), 3: ("Power", 10000, ""),
    4: ("Guts", 10000, ""), 5: ("Wit", 10000, ""), 8: ("Vision", 10000, "m"),
    9: ("Recovery", 100, "% HP"), 10: ("Start delay", 10000, "x"),
    21: ("Current speed", 10000, " m/s"), 22: ("Current speed", 10000, " m/s"),
    27: ("Target speed", 10000, " m/s"), 28: ("Lane change speed", 10000, " m/s"),
    31: ("Acceleration", 10000, " m/s²"),
}


def fmt_effect(e: dict) -> str:
    label, div, unit = SKILL_EFFECTS.get(e["type"], (f"Effect #{e['type']}", 10000, ""))
    v = e["value"] / div
    v = int(v) if v == int(v) else round(v, 4)
    sign = "+" if v > 0 and unit != "x" else ""
    return f"{label} {sign}{v}{unit}"


def clean_groups(groups: list) -> list:
    out = []
    for g in groups:
        out.append({
            "duration": g.get("base_time", 0) / 10000,
            "effects": [fmt_effect(e) for e in g.get("effects", [])],
            "condition": g.get("condition", ""),
            "precondition": g.get("precondition", ""),
        })
    return out


def flat(v) -> list:
    out = []
    for x in v or []:
        out.extend(flat(x) if isinstance(x, list) else [x])
    return out


def clean_skill(s: dict, server: str) -> dict:
    # Names: always the official Global name when it exists (like GameTora's "Global names"
    # option); GameTora's own translation only for skills Global doesn't have yet.
    gl = server == "global"
    en_loc = (s.get("loc") or {}).get("en", {})
    same_on_global = "condition_groups" not in en_loc  # JP version unchanged on Global
    if gl:
        s = {**s, **en_loc}
    out = {
        "id": s["id"],
        "name": s.get("name_en") or s["enname"],
        "name_jp": s["jpname"],
        "desc": (s.get("desc_en") if gl or same_on_global else None) or s["endesc"],
        "rarity": SKILL_RARITY.get(s["rarity"], str(s["rarity"])),
        "icon": s["iconid"],
        "cost": s.get("cost"),
        "tags": [SKILL_TAGS[t] for t in s.get("type", []) if t in SKILL_TAGS],
        "groups": clean_groups(s["condition_groups"]),
        "chars": flat(s.get("char", [])),          # outfits with it innate / unique
        "chars_event": flat(s.get("char_e", [])),  # outfits that get it from events
        "supports_hint": flat(s.get("sup_hint", [])),
        "supports_event": flat(s.get("sup_e", [])),
        "inherited": False,
    }
    return out


def build_skills(raw: list, server: str) -> list:
    skills = []
    for s in raw:
        if server == "global" and "en" in (s.get("unreleased") or []):
            continue
        sk = clean_skill(s, server)
        skills.append(sk)
        gv = s.get("gene_version")
        if gv:
            if server == "global":
                gv = {**gv, **((s.get("loc") or {}).get("en", {}).get("gene_version") or {})}
            inh = {**sk,
                   "id": gv["id"],
                   "name": (gv.get("name_en") or sk["name"]) + " (inherited)",
                   "desc": gv.get("desc_en") or sk["desc"],
                   "rarity": "Inherited Unique", "icon": gv.get("iconid", sk["icon"]),
                   "cost": gv.get("cost"), "groups": clean_groups(gv["condition_groups"]),
                   "inherited": True, "parent": sk["id"]}
            skills.append(inh)
    return skills


# ---------------------------------------------------------------- supports
SUPPORT_RARITY = {1: "R", 2: "SR", 3: "SSR"}
LEVELS = [1, 5, 10, 15, 20, 25, 30, 35, 40, 45, 50]
BASE_MAX = {1: 20, 2: 25, 3: 30}  # max level at 0LB


def effect_table(effects: list) -> dict:
    """{effect_id: [value at each of LEVELS]} with -1 carried forward."""
    table = {}
    for row in effects:
        vals, cur = [], 0
        for v in row[1:]:
            cur = cur if v == -1 else v
            vals.append(cur)
        table[str(row[0])] = vals
    return table


def build_supports(raw: list, server: str) -> list:
    out = []
    for c in raw:
        if server == "global" and not c.get("release_en"):
            continue
        gl = server == "global"
        out.append({
            "id": c["support_id"],
            "char_id": c["char_id"],
            "name": (c.get("name_en_gl") if gl else None) or c.get("char_name") or c["name_jp"],
            "name_jp": c["name_jp"],
            "title": (c.get("title_en_gl") if gl else None) or c.get("title_en") or c.get("title_ja", ""),
            "rarity": SUPPORT_RARITY[c["rarity"]],
            "type": c["type"],
            "obtained": c["obtained"],
            "free": c["obtained"] != "gacha",
            "release": c.get("release_en") if gl else c.get("release"),
            "effects": effect_table(c["effects"]),
            "max_level": {str(lb): BASE_MAX[c["rarity"]] + 5 * lb for lb in range(5)},
            "unique": c.get("unique"),
            "hint_skills": c.get("hints", {}).get("hint_skills", []),
            "hint_stats": c.get("hints", {}).get("hint_others", []),
            "event_skills": (c.get("event_skills_en") if gl else None) or c.get("event_skills", []),
        })
    return out


# ---------------------------------------------------------------- outfits
VERSION_LABELS = {None: "Original", "new_year": "New Year", "fall_festival": "Fall Festival",
                  "anime_collab": "Anime Collab", "summer_trip": "Summer Trip", "sports_fest": "Sports Fest",
                  "larc": "L'Arc", "tracen_ken": "Tracen-ken", "five_point_five_anni": "5.5th Anniversary",
                  "shuntaisai": "Spring Festival", "gff": "GFF", "uaf": "UAF", "grand_live": "Grand Live",
                  "full_armor": "Full Armor", "beyond_dreams": "Beyond Dreams"}


def version_label(v):
    return VERSION_LABELS.get(v) or str(v).replace("_", " ").title()


APT_KEYS = ["Turf", "Dirt", "Sprint", "Mile", "Medium", "Long",
            "Front Runner", "Pace Chaser", "Late Surger", "End Closer"]


def build_outfits(raw: list, chars: dict, server: str) -> list:
    out = []
    for c in raw:
        gl = server == "global"
        if gl and not c.get("release_en"):
            continue
        title = (c.get("title_en_gl") if gl else None) or f"[{c['title']}]"
        out.append({
            "id": c["card_id"],
            "char_id": c["char_id"],
            "name": c["name_en"],
            "name_jp": c["name_jp"],
            "title": title,
            "version": version_label(c.get("version")),
            "rarity": c["rarity"],
            "release": c.get("release_en") if gl else c.get("release"),
            "aptitude": dict(zip(APT_KEYS, c["aptitude"])),
            "stat_bonus": c.get("stat_bonus"),
            # base_stats are the stats at the outfit's own rarity
            "stats": {**{str(i + 2): c.get(k) for i, k in enumerate(
                ["two_star_stats", "three_star_stats", "four_star_stats", "five_star_stats"])
                if c.get(k)}, str(c["rarity"]): c.get("base_stats")},
            "skills_unique": c.get("skills_unique", []),
            "skills_innate": c.get("skills_innate", []),
            "skills_awakening": (c.get("skills_awakening_en") if gl else None)
                                or c.get("skills_awakening", []),
            "skills_event": c.get("skills_event", []),
            "color": chars.get(c["char_id"], {}).get("color_main"),
        })
    return out


# ---------------------------------------------------------------- characters
YEARS = ["Junior", "Classic", "Senior"]
MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def turn_label(t: int) -> str:
    if not t or t > 72:
        return f"Turn {t}"
    y, r = divmod(t - 1, 24)
    return f"{YEARS[y]} {'Early' if r % 2 == 0 else 'Late'} {MONTHS[r // 2]}"


def build_characters(chars: list, objectives: list) -> dict:
    objs = {}
    for o in objectives:
        objs.setdefault(o["char_id"], o)
    out = {}
    for c in chars:
        if not c.get("playable"):
            continue
        goals = []
        for g in objs.get(c["char_id"], {}).get("objectives", []):
            races = " / ".join(r.get("name_en") or r.get("name_ja", "?") for r in g.get("races", []))
            v = g.get("cond_value") or 0
            if g.get("cond_type") == 1:
                req = f"Top {v}" if v else "Run"
            else:
                req = f"Goal ({g.get('cond_type')}:{v})"
            goals.append({"turn": turn_label(g.get("turn", 0)), "races": races or "—", "req": req})
        out[str(c["char_id"])] = {
            "name": c["name_en"], "name_jp": c.get("name_ja"),
            "birthday": f"{c.get('birth_month')}/{c.get('birth_day')}" if c.get("birth_month") else None,
            "height": c.get("height"), "sizes": c.get("three_sizes"),
            "va": c.get("va_en") or c.get("va_ja"), "va_jp": c.get("va_ja"),
            "color": c.get("color_main"), "rl": c.get("rl"), "url": c.get("url_name"),
            "objectives": goals,
        }
    return out


# ---------------------------------------------------------------- races
TRACKS = {10001: "Sapporo", 10002: "Hakodate", 10003: "Niigata", 10004: "Fukushima",
          10005: "Nakayama", 10006: "Tokyo", 10007: "Chukyo", 10008: "Kyoto",
          10009: "Hanshin", 10010: "Kokura", 10101: "Oi", 10103: "Kawasaki",
          10104: "Funabashi", 10105: "Morioka", 10201: "Longchamp", 10202: "Santa Anita Park"}
GRADES = {100: "G1", 200: "G2", 300: "G3", 400: "OP", 700: "Pre-OP"}
SEASONS = {0: "Any", 1: "Spring", 2: "Summer", 3: "Autumn", 4: "Winter", 5: "Spring"}
DIRECTIONS = {1: "Right", 2: "Left", 4: "Straight"}
COURSES = {1: "", 2: "Inner", 3: "Outer", 4: "Outer→Inner"}
TIMES = {2: "Day", 3: "Evening", 4: "Night"}


def distance_type(m: int) -> str:
    return "Sprint" if m <= 1400 else "Mile" if m <= 1800 else "Medium" if m <= 2400 else "Long"


def build_races(raw: list, server: str) -> list:
    out = []
    for r in raw:
        if server == "global" and "en" in (r.get("unreleased_servers") or []):
            continue
        out.append({
            "id": r["id"], "name": r["name_en"], "name_jp": r["name_ja"],
            "grade": GRADES.get(r["grade"], str(r["grade"])),
            "track": TRACKS.get(r["track"], str(r["track"])),
            "terrain": "Turf" if r["terrain"] == 1 else "Dirt",
            "distance": r["distance"], "distance_type": distance_type(r["distance"]),
            "direction": DIRECTIONS.get(r["direction"], ""),
            "course": COURSES.get(r["course"], ""),
            "season": SEASONS.get(r["season"], ""), "time": TIMES.get(r["time"], ""),
            "entries": r.get("entries"),
            "years": r.get("list_ura", []),
            "banner": r.get("banner_id"),
        })
    return out


# ---------------------------------------------------------------- images
def image_jobs(raw: dict) -> list:
    jobs = []
    for c in raw["support-cards"]:
        sid = c["support_id"]
        jobs.append((f"/images/umamusume/supports/support_card_s_{sid}.png", f"supports/{sid}.png"))
        jobs.append((f"/images/umamusume/supports/tex_support_card_{sid}.png", f"supports/full/{sid}.png"))
    for c in raw["character-cards"]:
        jobs.append((f"/images/umamusume/characters/chara_stand_{c['char_id']}_{c['card_id']}.png",
                     f"outfits/{c['card_id']}.png"))
        jobs.append((f"/images/umamusume/characters/thumb/chara_stand_{c['char_id']}_{c['card_id']}.png",
                     f"outfits/thumb/{c['card_id']}.png"))
    for ch in raw["characters"]:
        if ch.get("playable"):
            jobs.append((f"/images/umamusume/characters/icons/chr_icon_{ch['char_id']}.png",
                         f"chars/{ch['char_id']}.png"))
    for icon in sorted({s["iconid"] for s in raw["skills"]}):
        jobs.append((f"/images/umamusume/skill_icons/utx_ico_skill_{icon}.png", f"skills/{icon}.png"))
    for r in raw["races"]:
        if r.get("banner_id"):
            jobs.append((f"/images/umamusume/race_banners/thum_race_rt_000_{r['banner_id']}_00.png",
                         f"races/{r['banner_id']}.png"))
    return jobs


MEDIA = "https://media.gametora.com/umamusume"


def chibi_head(png: bytes, frac: float = 0.70, size: int = 128) -> bytes:
    """Crop the head of a chibi render into a square emoji (transparent background)."""
    import io
    from PIL import Image
    im = Image.open(io.BytesIO(png)).convert("RGBA")
    x0, y0, x1, y1 = im.getchannel("A").getbbox()
    band = im.crop((0, y0, im.width, y0 + int((y1 - y0) * frac)))
    band = band.crop(band.getchannel("A").getbbox())
    side = max(band.size)
    sq = Image.new("RGBA", (side, side), (0, 0, 0, 0))
    sq.paste(band, ((side - band.width) // 2, (side - band.height) // 2))
    out = io.BytesIO()
    sq.resize((size, size), Image.LANCZOS).save(out, "PNG", optimize=True)
    return out.getvalue()


def build_emojis(raw: dict) -> None:
    """assets/emoji/<outfit id>.png from GameTora's chibi renders (only new outfits)."""
    try:
        import PIL  # noqa: F401
    except ImportError:
        print("  emoji: Pillow not installed, skipped")
        return
    todo = [c["card_id"] for c in raw["character-cards"]
            if not (ASSETS / "emoji" / f"{c['card_id']}.png").exists()
            and not (ASSETS / "emoji" / f"{c['card_id']}.missing").exists()]
    print(f"  emoji: {len(todo)} to build")
    (ASSETS / "emoji").mkdir(parents=True, exist_ok=True)
    for cid in todo:
        path = ASSETS / "emoji" / f"{cid}.png"
        try:
            path.write_bytes(chibi_head(http_get(f"{MEDIA}/characters/chibi/{cid}_0010.png")))
        except urllib.error.HTTPError:
            path.with_suffix(".missing").touch()
        except (urllib.error.URLError, OSError) as e:
            print(f"    skip {cid}: {e}")
        time.sleep(DELAY)


def download_images(raw: dict) -> None:
    jobs = [(u, ASSETS / p) for u, p in image_jobs(raw)]
    todo = [(u, p) for u, p in jobs if not p.exists() and not p.with_suffix(".missing").exists()]
    print(f"  images: {len(jobs)} total, {len(todo)} to download")
    for i, (url, path) in enumerate(todo, 1):
        path.parent.mkdir(parents=True, exist_ok=True)
        for attempt in range(4):
            try:
                data = http_get(BASE + url)
                if not data.startswith(b"\x89PNG"):
                    raise ValueError("not a png")
                path.write_bytes(data)
                break
            except (urllib.error.HTTPError, ValueError):
                path.with_suffix(".missing").touch()
                break
            except (urllib.error.URLError, OSError) as e:  # network hiccup: retry
                if attempt == 3:
                    print(f"    giving up on {url}: {e}")
                time.sleep(2 * (attempt + 1))
        if i % 100 == 0:
            print(f"    {i}/{len(todo)}")
        time.sleep(DELAY)


def update_events() -> None:
    """Fetch the GPL-3.0 event data and keep it with its license notice."""
    d = DATA / "events"
    d.mkdir(parents=True, exist_ok=True)
    for name in ("characters", "supports"):
        raw = json.loads(http_get(f"{EVENTS_SRC}/{name}.json"))
        (d / f"{name}.json").write_text(json.dumps(raw, ensure_ascii=False, separators=(",", ":")),
                                        encoding="utf-8")
        print(f"  events/{name}: {len(raw)} entries")
    (d / "NOTICE.md").write_text(
        "Training event data in this folder comes from "
        "https://github.com/steve1316/uma-android-automation (src/data), licensed under GPL-3.0.\n"
        "It is redistributed unmodified (re-serialized) under the same license: "
        "https://www.gnu.org/licenses/gpl-3.0.html\n", encoding="utf-8")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-images", action="store_true")
    args = ap.parse_args()
    print("fetching data")
    raw = load_raw()
    chars = {c["char_id"]: c for c in raw["characters"]}
    for server in ("global", "jp"):
        d = DATA / server
        d.mkdir(parents=True, exist_ok=True)
        sets = {
            "skills": build_skills(raw["skills"], server),
            "supports": build_supports(raw["support-cards"], server),
            "outfits": build_outfits(raw["character-cards"], chars, server),
            "races": build_races(raw["races"], server),
        }
        for name, rows in sets.items():
            (d / f"{name}.json").write_text(json.dumps(rows, ensure_ascii=False, separators=(",", ":")),
                                            encoding="utf-8")
        print(f"  {server}: " + ", ".join(f"{k}={len(v)}" for k, v in sets.items()))
    (DATA / "characters.json").write_text(json.dumps(
        build_characters(raw["characters"], raw["ura-objectives"]), ensure_ascii=False,
        separators=(",", ":")), encoding="utf-8")
    (DATA / "support_effects.json").write_text(json.dumps(
        {str(e["id"]): {"name": e.get("name_en") or e.get("name_en_eon") or e.get("name_ja"), "desc": e.get("desc_en") or e.get("desc_en_eon") or "", "symbol": e.get("symbol")}
         for e in raw["support_effects"]}, ensure_ascii=False, indent=1), encoding="utf-8")
    (DATA / "meta.json").write_text(json.dumps(
        {"updated": time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime()),
         "hashes": json.loads((RAW / "hashes.json").read_text())}, indent=1))
    update_events()
    if not args.no_images:
        download_images(raw)
        build_emojis(raw)
    print("done")
    return 0


if __name__ == "__main__":
    sys.exit(main())
