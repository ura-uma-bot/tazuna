"""Training events for every outfit and support card (JP and Global), from GameTora's page data.

Each card page on GameTora has a Next.js data file (`/_next/data/<build>/umamusume/<section>/<url>.json`)
whose `pageProps.eventData.en` is plain JSON: event names (English once GameTora has translated them,
Japanese before that) and the reward list of each choice. Rewards are rendered here into English
text, with skill names taken from the same Global-name lookup the rest of the bot uses.

Output (keyed by outfit / support id):
    data/events/outfits.json   {"100101": {"Event name": ["choice 1 rewards", "choice 2 rewards"]}}
    data/events/supports.json

Only cards that are new, or still have untranslated (Japanese) event names, are fetched on a normal run;
every card is refreshed once a week (Monday) or with --full-events.
"""
import json
import re
import time
import urllib.error

CJK = re.compile("[぀-ヿ一-鿿]")
ARROW = "❯"
STATS = {"sp": "Speed", "st": "Stamina", "po": "Power", "gu": "Guts", "in": "Wit"}
VALUED = {
    **STATS, "en": "Energy", "me": "Max Energy", "mo": "Mood", "pt": "Skill points", "fa": "Fans",
    "5s": "All stats", "ls": "Last trained stat", "app": "Aptitude points", "pa": "Passion",
    "mn": "Mental", "mt": "Least-held performance token", "yhs_tix": "Onsen tickets",
    "all_disc": "All discipline levels", "veggies": "All vegetables",
    "ntsr": "Next turn: specialty rate of all supports", "track_hint": "Track skill hint",
    "ttl_gauge_all": "All instruction gauges", "stat_not_disabled": "Stat without a disabled facility",
    "hi_s": "Highest stat", "lo_s": "Lowest stat", "ken_ing": "Ingredients", "shun_act_low": "Lowest activity level",
}
FIXED = {
    "fe": "Full energy recovery", "ha": "Heal all negative statuses", "no": "Nothing happens",
    "rr": "Normal race rewards", "ee": "Event chain ends", "ds": "Dating unlocked",
    "rf": "Red fragment", "bf": "Blue fragment", "yf": "Yellow fragment",
    "expensive_races": "Races cost more energy", "yhs_sr": "Super recovery on next bath",
    "brian_tryhard": "Harder training goals, bigger rewards",
    "motivation_good": "※ If mood is Good or better:", "motivation_not_good": "※ If mood is Normal or worse:",
    "result_good": "※ Good result:", "result_average": "※ Average result:", "result_bad": "※ Bad result:",
    "other_cases": "※ Otherwise:", "most_trained": "※ Depends on the most trained stat:",
    "highest_facility": "※ Depends on the highest facility level:",
    "both_previous_chain_good": "※ If both previous chain events went well:",
    "both_previous_chain_bad": "※ If both previous chain events went badly:",
    "one_previous_chain_good": "※ If one previous chain event went well:",
    "race_only": "Can only race next turn", "rest_only": "Can only rest next turn",
    "rtu": "Race the next turn", "race_related_hint": "Hint for a skill related to the race",
}
TYPES = {"ft": "after first training", "at": "random after training", "ny": "date before New Year",
         "fs": "after Finals, max bond", "ff": "after Finals, bond not maxed",
         "tf": "failed training together", "pd": "dating starts"}
STYLES = {1: "Front Runner", 2: "Pace Chaser", 3: "Late Surger", 4: "End Closer"}
GRADES = {100: "G1", 200: "G2", 300: "G3", 400: "OP", 700: "Pre-OP"}
CLASSES = {1: "Junior", 2: "Classic", 3: "Senior"}
DIVIDERS = {"di", "di_s"}
MOODS = {1: "Awful", 2: "Bad", 3: "Normal", 4: "Good", 5: "Great"}
SEASONS = {"spring": "Spring", "summer": "Summer", "autumn": "Autumn", "fall": "Autumn", "winter": "Winter"}
YEARS = {1: "Junior", 2: "Classic", 3: "Senior"}
MONTHS = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()
unknown: set = set()


def many(n, word: str) -> str:
    """'1 stat', '2 stats', '1-2 stats' (n may be an int or a string)."""
    n = 1 if n is None else n
    return f"{n} {word}" if str(n) == "1" else f"{n} {word}s"


def nth(n) -> str:
    try:
        n = int(n)
    except (TypeError, ValueError):
        return str(n)
    return f"{n}{'th' if 10 <= n % 100 <= 20 else {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')}"


class Renderer:
    def __init__(self, names: dict):
        self.skill = names["skills"]
        self.char = names["chars"]
        self.status = names["status"]
        self.race = names["races"]
        self.event = names["events"]

    def reward(self, r: dict, owner: str) -> str:
        t, v, d = r.get("t"), r.get("v"), r.get("d")
        if isinstance(v, int):
            v = f"{v:+d}"
        rnd = "(random) " if r.get("r") else ""
        sk = lambda x: self.skill.get(x, f"skill {x}")
        st = lambda x: self.status.get(x, f"status {x}")
        rc = lambda x: self.race.get(x, f"race {x}")
        ch = lambda x: self.char.get(x, f"character {x}")
        if t == "nl":
            return ""
        if t in VALUED:
            return f"{rnd}{VALUED[t]} {v}"
        if t in FIXED:
            return rnd + FIXED[t]
        out = {
            "rs": lambda: f"{many(d, 'random stat')} {v}",
            "unspecified_stats": lambda: f"{many(d, 'stat')} {v}",
            "sk": lambda: f"{sk(d)} hint {v}",
            "sg": lambda: f"Gain skill {sk(d)}",
            "sre": lambda: f"Lose skill {sk(d)}",
            "sr": lambda: " or ".join(f"{sk(x['d'])} hint {x['v']}" for x in d or []),
            "se": lambda: f"Status: {st(d)}",
            "he": lambda: f"Heal {st(d)}" if d is not None else "Heal a negative status",
            "hp": lambda: f"Heal {sk(d)}",
            "ps_h": lambda: f"※ If {sk(d)} was healed:", "ps_nh": lambda: f"※ If {sk(d)} was not healed:",
            "se_h": lambda: f"※ If {st(d)} was healed:", "se_nh": lambda: f"※ If {st(d)} was not healed:",
            "bo": lambda: f"{ch(d) if d is not None else owner} bond {v}",
            "bo_ch": lambda: f"{ch(9002)} bond {v}",
            "bo_l": lambda: f"Lowest-bond other support: bond {v}",
            "bo_l_c": lambda: f"{many(d, 'lowest-bond support')}: bond {v}",
            "bo_r": lambda: f"{d} random supports: bond {v}",
            "rc": lambda: f"Goal race changed to {rc(d)}",
            "rh": lambda: f"{rc(d)} gets harder",
            "ra": lambda: f"Goal race {rc(d)} removed",
            "rl": lambda: f"Can't race for {many(d, 'turn')}",
            "fd": lambda: f"{d} random trainings disabled for 1 turn",
            "et": lambda: f"Next turn: event 「{self.event.get(str(d), d)}」",
            "ttl_gauge": lambda: f"{ch(d)} instruction gauge {v}",
            "sga": lambda: f"Star gauge of {d} random characters {v}",
            "fans_minimum": lambda: f"※ With {d}+ fans:", "fans_maximum": lambda: f"※ With under {d} fans:",
            "sl": lambda: f"※ If {ch(d)} is scenario-linked:", "nsl": lambda: "※ If not scenario-linked:",
            "w_e": lambda: f"※ With {v} wins:",
            "brf": lambda: f"※ Affects the {nth(d)} event",
            "brp": lambda: f"※ Only if you picked option {v} in the {nth(d)} event",
            "bp2": lambda: f"※ If you picked option {v} in both previous chain events",
            "ct": lambda: f"※ {d}",
            "sc": lambda: self.condition(d),
            "pl": lambda: f"※ If {'/'.join(nth(x) for x in d)} place:",
            "gr": lambda: f"※ {'/'.join(GRADES.get(x, str(x)) for x in d)} race:",
            "co": lambda: f"※ In {SEASONS.get(d, d)}:",
            "mood_exact": lambda: f"※ If mood is {MOODS.get(d, d)}:",
            "mood_min": lambda: f"※ If mood is {MOODS.get(d, d)} or better:",
            "mood_max": lambda: f"※ If mood is {MOODS.get(d, d)} or worse:",
            "mood_or": lambda: f"※ If mood is {' or '.join(MOODS.get(x, str(x)) for x in d)}:",
            "energy_max": lambda: f"※ If energy is {d} or less:",
            "energy_min": lambda: f"※ If energy is {d} or more:",
            "se_has": lambda: f"※ If you have {st(d)}:",
            "se_r": lambda: f"Remove status {st(d)}",
            "event_unlock": lambda: "Unlocks a follow-up event",
            "event_block": lambda: "Blocks a later event",
            "noa": lambda: f"※ Not if {self.char.get(d // 100, d)} is in the race",
            "brg": lambda: f"※ Branch of the {nth(d)} event",
            "forced_strat": lambda: f"Running style fixed to {STYLES.get(d, d)}",
            "oofa": lambda: f"{VALUED.get(d, d)} training back to normal",
            "rl_date": lambda: f"Can't race until {YEARS.get(d[0], d[0])} {'Early' if d[2] == 1 else 'Late'} {MONTHS[d[1] - 1]}",
        }.get(t)
        if out:
            try:
                return rnd + out()
            except (TypeError, KeyError, ValueError):
                unknown.add(f"{t}(bad data)")
                return f"{rnd}{t} {v if v is not None else ''}".strip()
        unknown.add(t)
        return f"{rnd}{t} {v if v is not None else ''}".strip()

    @staticmethod
    def condition(c) -> str:
        if isinstance(c, list) and c and c[0] == "s_gn_race_wn_c" and len(c) >= 4:
            return f"※ After {c[3]}+ {GRADES.get(c[2], c[2])} wins in a row as {STYLES.get(c[1], c[1])}:"
        if isinstance(c, list) and c and c[0] == "class" and len(c) >= 2:
            return f"※ In {CLASSES.get(c[1], c[1])} year:"
        return f"※ {c[0] if isinstance(c, list) and c else c}"

    def choice(self, rewards: list, owner: str) -> str:
        groups, pcts = [[]], [None]
        for r in rewards:
            if r.get("t") in DIVIDERS:
                groups.append([])
                pcts.append(r.get("d"))
            else:
                groups[-1].append(self.reward(r, owner))
        groups = ["\n".join(x for x in g if x) for g in groups]
        groups = [(p, g) for p, g in zip(pcts, groups) if g]
        if len(groups) == 1:
            return groups[0][1]
        parts = [g if not p else f"(~{str(p).lstrip('~')}%) {g}" for p, g in groups]
        return "Randomly either\n----------\n" + "\n----------\n".join(parts)

    def card(self, ev: dict, owner: str) -> dict:
        out = {}
        for cat, entries in ev.items():
            if not isinstance(entries, list):
                continue  # e.g. "nyear": "s" (stat code only)
            for i, e in enumerate(entries):
                if not isinstance(e, dict) or "n" not in e:
                    continue
                name = e["n"]
                if e.get("relevant_char") is not None:
                    name += f" · {self.char.get(e['relevant_char'], e['relevant_char'])}"
                elif cat in ("arrows", "dates"):
                    name = f"({ARROW * (i + 1)}) {name}"
                if e.get("type") in TYPES:
                    name += f" ({TYPES[e['type']]})"
                while name in out:
                    name += " "
                out[name] = [self.choice(c.get("r") or [], owner) for c in e.get("c") or []]
        return out


def has_cjk(events: dict) -> bool:
    return any(CJK.search(n) for n in events)


def update(http_get, base: str, data_dir, raw: dict, full: bool, delay: float) -> None:
    d = data_dir / "events"
    d.mkdir(parents=True, exist_ok=True)
    chars = {c["char_id"]: c.get("name_en") or c.get("en_name") for c in raw["characters"]}
    for s in raw["support-cards"]:
        chars.setdefault(s["char_id"], s.get("char_name"))
    rend = Renderer({
        "skills": {s["id"]: s.get("name_en") or s.get("enname") or s.get("jpname") for s in raw["skills"]},
        "chars": chars,
        "status": {s["id"]: s.get("name_en") or s.get("name_en_eon") or s.get("name_jp") for s in raw["status-effects"]},
        "races": {r["id"]: r.get("name_en") or r.get("name_ja") for r in raw["races"]},
        "events": raw["dict/te_names_by_id_en"],
    })
    html = http_get(f"{base}/umamusume/supports").decode("utf-8", "replace")
    build = re.search(r'"buildId":"([^"]+)"', html).group(1)
    jobs = [("outfits", "characters", c["card_id"], c["url_name"], chars.get(c["char_id"], ""), c.get("release_en"))
            for c in raw["character-cards"]]
    jobs += [("supports", "supports", s["support_id"], s["url_name"], chars.get(s["char_id"], ""), s.get("release_en"))
             for s in raw["support-cards"]]
    store = {}
    for kind in ("outfits", "supports"):
        f = d / f"{kind}.json"
        store[kind] = json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}
    todo = [j for j in jobs if full or str(j[2]) not in store[j[0]]
            or (j[5] and has_cjk(store[j[0]][str(j[2])]))]  # on Global, waiting for translation
    print(f"  events: {len(todo)} card pages to fetch ({'full' if full else 'incremental'})")
    cache = data_dir.parent / "scraper" / ".raw" / "events"
    cache.mkdir(parents=True, exist_ok=True)
    for kind, _, cid, _, owner, _ in jobs:  # re-render what we already have (renderer may have changed)
        f = cache / f"{kind}_{cid}.json"
        if f.exists():
            store[kind][str(cid)] = rend.card(json.loads(f.read_text(encoding="utf-8")), owner)
    failed = 0
    for n, (kind, section, cid, url, owner, _) in enumerate(todo, 1):
        for attempt in range(3):
            try:
                page = json.loads(http_get(f"{base}/_next/data/{build}/umamusume/{section}/{url}.json"))
                ev = (page.get("pageProps") or {}).get("eventData") or {}
                ev = json.loads(ev["en"]) if isinstance(ev, dict) and ev.get("en") else {}
                (cache / f"{kind}_{cid}.json").write_text(json.dumps(ev, ensure_ascii=False), encoding="utf-8")
                store[kind][str(cid)] = rend.card(ev, owner)
                break
            except urllib.error.HTTPError as e:
                if e.code == 404:  # site redeployed mid-run, or the page is gone
                    html = http_get(f"{base}/umamusume/supports").decode("utf-8", "replace")
                    build = re.search(r'"buildId":"([^"]+)"', html).group(1)
                if attempt == 2:
                    failed += 1
            except (urllib.error.URLError, OSError, ValueError):
                if attempt == 2:
                    failed += 1
                time.sleep(2 * (attempt + 1))
        if n % 100 == 0:
            print(f"    {n}/{len(todo)}")
        time.sleep(delay)
    for kind in ("outfits", "supports"):
        rows = dict(sorted(store[kind].items(), key=lambda kv: int(kv[0])))
        (d / f"{kind}.json").write_text(json.dumps(rows, ensure_ascii=False, separators=(",", ":")),
                                        encoding="utf-8")
    print(f"  events: outfits={len(store['outfits'])} supports={len(store['supports'])} failed={failed}"
          + (f" unknown reward codes={sorted(unknown)}" if unknown else ""))
