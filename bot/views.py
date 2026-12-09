"""Components V2 layouts. Images are linked (GitHub), never uploaded.

Every button is a persistent DynamicItem whose custom_id carries the full state,
so buttons keep working after restarts and never time out. Modes (prefix):
  tz|...        navigate a private (ephemeral) reply
  tzp|...       post a public copy in the channel
  tzs<uid>|...  navigate a public copy shared by <uid>; "tzs<uid>|X" deletes it
"""
import re

import discord
from discord import ui

import emojis
from data import Store, asset, norm

STORE: Store | None = None  # set by main.py
_SHARER: int | None = None   # who shared the message being built (None = private reply)

LEVELS = [1, 5, 10, 15, 20, 25, 30, 35, 40, 45, 50]
TYPE_COLOR = {"speed": 0x2F9BFF, "stamina": 0xFF6B4A, "power": 0xFFA82E, "guts": 0xFF5FA2,
              "intelligence": 0x3FCF8E, "friend": 0xF5C542, "group": 0xF5C542}
RARITY_COLOR = {"Normal": 0xB0B8C4, "Gold": 0xF5C542, "Unique": 0xC77DFF,
                "Inherited Unique": 0x9D7BD8, "Evolved": 0x5BD1FF}
LB_LABEL = ["0LB", "1LB", "2LB", "3LB", "MLB"]
SERVER_TAG = {"global": "🌐 Global", "jp": "🇯🇵 JP"}
UMA_TABS = [("st", "📊", "Stats"), ("sk", "✨", "Skills"), ("ev", "📅", "Events"), ("ca", "🏁", "Career"),
            ("pr", "👤", "Profile")]


# ------------------------------------------------------------------ persistent buttons
class Act(ui.DynamicItem[ui.Button], template=r"(?P<mode>tz(?:p|s\d+)?)\|(?P<data>.+)"):
    def __init__(self, data: str, mode: str = "tz", **button_kw):
        super().__init__(ui.Button(custom_id=f"{mode}|{data}"[:100], **button_kw))
        self.data, self.mode = data, mode

    @classmethod
    async def from_custom_id(cls, interaction, item, match: re.Match):
        return cls(match["data"], match["mode"])

    async def callback(self, interaction: discord.Interaction):
        if self.mode == "tzp":
            await interaction.response.send_message(view=build(self.data, sharer=interaction.user.id))
            return
        sharer = int(self.mode[3:]) if self.mode.startswith("tzs") else None
        if self.data == "X":
            perms = interaction.permissions
            if interaction.user.id != sharer and not (perms and perms.manage_messages):
                await interaction.response.send_message(
                    "Only the person who shared this (or a moderator) can delete it.", ephemeral=True)
                return
            await interaction.response.defer()
            await interaction.delete_original_response()
            return
        await interaction.response.edit_message(view=build(self.data, sharer=sharer))


def mode() -> str:
    return f"tzs{_SHARER}" if _SHARER else "tz"


def nav(data: str, label: str, active: bool = False, emoji: str | None = None) -> Act:
    style = discord.ButtonStyle.primary if active else discord.ButtonStyle.secondary
    return Act(data, mode(), label=label, emoji=emoji, style=style, disabled=active)


def share_row(data: str, shared: bool) -> list:
    if _SHARER:
        return [ui.ActionRow(Act("X", mode(), label="Delete", emoji="🗑️",
                                 style=discord.ButtonStyle.danger))]
    if shared:
        return []
    return [ui.ActionRow(Act(data, "tzp", label="Share in channel", emoji="📢",
                             style=discord.ButtonStyle.success))]


def build(data: str, sharer: int | None = None) -> ui.LayoutView:
    """Rebuild a view from a button state string (sharer set = public copy)."""
    global _SHARER
    prev, _SHARER = _SHARER, sharer
    try:
        return _build(data, sharer is not None)
    finally:
        _SHARER = prev


def _build(data: str, shared: bool) -> ui.LayoutView:
    p = data.split("|")
    k = p[0]
    if k == "U":
        return outfit_view(p[1], int(p[2]), p[3], int(p[4]), shared)
    if k == "C":
        return card_view(p[1], int(p[2]), int(p[3]), shared,
                         p[4] if len(p) > 4 else "ef", int(p[5]) if len(p) > 5 else 0)
    if k == "S":
        return skill_view(p[1], int(p[2]), p[3] == "1", shared)
    if k == "CC":
        return compare_cards_view(p[1], [int(x) for x in p[3].split(",")], int(p[2]), shared)
    if k == "CU":
        return compare_umas_view(p[1], [int(x) for x in p[2].split(",")], shared)
    if k == "R":
        return race_search_view(p[1], *p[2:7], shared=shared)
    if k == "D":
        import deck
        return deck.deck_view(STORE, int(p[1]), None, int(p[2]), deck.get(int(p[1]), int(p[2])), shared)
    if k == "DK":
        import deck
        return deck.panel_for(int(p[1]), int(p[2]))
    if k == "ST":
        import standings
        return standings.view(shared)
    raise ValueError(data)


# ------------------------------------------------------------------ helpers
def wrap(cont: ui.Container) -> ui.LayoutView:
    v = ui.LayoutView(timeout=None)
    v.add_item(cont)
    return v


def color_of(hex_str: str | None, default: int = 0x7F8C8D) -> int:
    try:
        return int(hex_str, 16) if hex_str else default
    except ValueError:
        return default


def section(text: str, image: str | None) -> ui.Item:
    if image:
        return ui.Section(ui.TextDisplay(text), accessory=ui.Thumbnail(image))
    return ui.TextDisplay(text)


def names(sd, ids: list, limit: int = 40) -> str:
    out = [sd.skills[i]["name"] for i in ids if i in sd.skills]
    if not out:
        return "—"
    more = f" … +{len(out) - limit}" if len(out) > limit else ""
    return ", ".join(out[:limit]) + more


def footer(server: str) -> ui.TextDisplay:
    return ui.TextDisplay(f"-# {SERVER_TAG[server]} · data from GameTora · updated {STORE.meta['updated']}")


def lb_row(prefix: str, suffix: str, lb: int) -> ui.ActionRow:
    return ui.ActionRow(*[nav(f"{prefix}|{i}{suffix}", LB_LABEL[i], i == lb) for i in range(5)])


# ------------------------------------------------------------------ events
EV_SOURCE = "-# Events: [uma-android-automation](https://github.com/steve1316/uma-android-automation) (GPL-3.0), Global text"


def _outcome(text: str) -> str:
    text = re.sub(r"\n-{3,}\n", " ┃ ", text.strip())
    text = text.replace("Randomly either ┃", "Random: ").replace("\n\n", "\n")
    return text.replace("\n", " · ")


def event_pages(events: dict, limit: int = 3000) -> list[str]:
    pages, cur = [], ""
    for name, choices in events.items():
        labels = {1: [""], 2: ["Top", "Bot"], 3: ["Top", "Mid", "Bot"]}.get(len(choices)) \
            or [str(i) for i in range(1, len(choices) + 1)]
        lines = [f"**{name.replace(chr(10), ' · ')}**"]
        for lab, out in zip(labels, choices):
            lines.append(f"> {'`' + lab + '` ' if lab else ''}{_outcome(out)}")
        block = "\n".join(lines)[:limit] + "\n"
        if cur and len(cur) + len(block) > limit:
            pages.append(cur)
            cur = ""
        cur += block
    if cur:
        pages.append(cur)
    return pages or ["No event data for this one yet."]


def page_row(prefix: str, page: int, total: int) -> ui.ActionRow:
    return ui.ActionRow(
        nav(f"{prefix}|{max(page - 1, 0)}", "Prev", emoji="◀️") if page > 0 else
        Act(f"{prefix}|x0", mode(), label="Prev", emoji="◀️", style=discord.ButtonStyle.secondary, disabled=True),
        Act(f"{prefix}|n{page}", mode(), label=f"{page + 1}/{total}", style=discord.ButtonStyle.secondary, disabled=True),
        nav(f"{prefix}|{page + 1}", "Next", emoji="▶️") if page + 1 < total else
        Act(f"{prefix}|x1", mode(), label="Next", emoji="▶️", style=discord.ButtonStyle.secondary, disabled=True))


# ------------------------------------------------------------------ /uma
APT_ROWS = [("Track", ["Turf", "Dirt"]), ("Distance", ["Sprint", "Mile", "Medium", "Long"]),
            ("Style", ["Front Runner", "Pace Chaser", "Late Surger", "End Closer"])]
STAT_NAMES = ["SPD", "STA", "POW", "GUT", "WIT"]


def _uma_stats(sd, o: dict, stars: int) -> str:
    apt = "\n".join(f"{label:<9}" + "  ".join(f"{k.split()[0]} {o['aptitude'][k]}" for k in keys)
                    for label, keys in APT_ROWS)
    st = o["stats"].get(str(stars)) or []
    bonus = o.get("stat_bonus") or [0] * 5
    stats = "  ".join(f"{n} {v}" for n, v in zip(STAT_NAMES, st)) or "—"
    growth = "  ".join(f"{n} +{b}%" for n, b in zip(STAT_NAMES, bonus) if b) or "none"
    return (f"**Aptitude**\n```\n{apt}\n```**Base stats at {stars}★**\n```\n{stats}\n```"
            f"**Growth rate**\n```\n{growth}\n```")


def _uma_skills(sd, o: dict) -> str:
    gold, white = [], []
    for src, ids in (("innate", o["skills_innate"]), ("awakening", o["skills_awakening"])):
        for i in ids:
            s = sd.skills.get(i)
            if s:
                (gold if s["rarity"] == "Gold" else white).append(f"{s['name']} *({src})*")
    lines = [f"🟣 **Unique**\n{names(sd, o['skills_unique'])}",
             "🟡 **Gold**\n" + (", ".join(gold) or "—"),
             "⚪ **White**\n" + (", ".join(white) or "—"),
             f"🎲 **Event skill hints**\n{names(sd, o['skills_event'])}"]
    return "\n\n".join(lines)


def _uma_career(o: dict) -> str:
    ch = STORE.characters.get(str(o["char_id"]), {})
    goals = ch.get("objectives") or []
    if not goals:
        return "No career objectives found."
    rows = [f"`{n:>2}` **{g['races']}** — {g['req']}\n-# {g['turn']}" for n, g in enumerate(goals, 1)]
    return "**Career objectives (URA)**\n" + "\n".join(rows)


def _uma_profile(o: dict) -> str:
    ch = STORE.characters.get(str(o["char_id"]), {})
    if not ch:
        return "No profile data."
    sz = ch.get("sizes") or {}
    out = [f"**Birthday:** {ch.get('birthday') or '—'}", f"**Height:** {ch.get('height') or '—'} cm"]
    if sz:
        out.append(f"**Three sizes:** B{sz.get('b')} W{sz.get('w')} H{sz.get('h')}")
    out.append(f"**Voice:** {ch.get('va') or '—'}")
    rl = ch.get("rl") or {}
    if rl:
        earn = f"¥{rl['earnings']:,}" if rl.get("earnings") else "—"
        out.append(f"\n**Real-life racehorse**\nActive {rl.get('active', '—')} · record {rl.get('record', '—')} "
                   f"({rl.get('races', '?')} races) · earnings {earn}")
    if ch.get("url"):
        out.append(f"\n[GameTora page](https://gametora.com/umamusume/characters/{ch['url']})")
    return "\n".join(out)


def outfit_view(server: str, oid: int, tab: str = "st", stars: int = 0, shared: bool = False) -> ui.LayoutView:
    sd = STORE[server]
    o = sd.outfits[oid]
    page = stars if tab == "ev" else 0  # the 5th field is the page number on the Events tab
    stars = stars or o["rarity"]
    pages = event_pages(STORE.events_chars.get(norm(o["name"]), {})) if tab == "ev" else []
    page = min(page, max(len(pages) - 1, 0))
    head = (f"## {emojis.of(oid)} {o['name']}\n**{o['title']}** · {o.get('version', 'Original')} {'★' * o['rarity']}\n"
            f"{o['name_jp']} · released {o['release'] or '—'}")
    body = {"st": lambda: _uma_stats(sd, o, stars), "sk": lambda: _uma_skills(sd, o),
            "ca": lambda: _uma_career(o), "pr": lambda: _uma_profile(o),
            "ev": lambda: pages[page] + "\n" + EV_SOURCE}[tab]()
    st = "1" if shared else "0"
    c = ui.Container(section(head, asset(f"outfits/{oid}.png")),
                     ui.ActionRow(*[nav(f"U|{server}|{oid}|{t}|00", label, t == tab, emoji)
                                    for t, emoji, label in UMA_TABS]),
                     ui.Separator(), ui.TextDisplay(body[:3500]),
                     accent_colour=color_of(o.get("color")))
    siblings = sorted((x for x in sd.outfits.values() if x["char_id"] == o["char_id"]),
                      key=lambda x: (x.get("release") or "9", x["id"]))
    if len(siblings) > 1:
        for i in range(0, min(len(siblings), 10), 5):
            c.add_item(ui.ActionRow(*[nav(f"U|{server}|{x['id']}|{tab if tab != 'ev' else 'st'}|000",
                                          x.get("version", "Original")[:80], x["id"] == oid,
                                          emojis.partial(x["id"]) or "👗")
                                      for x in siblings[i:i + 5]]))
    if tab == "st":
        c.add_item(ui.ActionRow(*[nav(f"U|{server}|{oid}|st|{s}", f"{s}★", s == stars)
                                  for s in range(o["rarity"], 6)]))
    if tab == "ev" and len(pages) > 1:
        c.add_item(page_row(f"U|{server}|{oid}|ev", page, len(pages)))
    for item in share_row(f"U|{server}|{oid}|{tab}|{page if tab == 'ev' else stars}", shared):
        c.add_item(item)
    c.add_item(footer(server))
    return wrap(c)


# ------------------------------------------------------------------ /card
def effect_lines(card: dict, lb: int) -> list[str]:
    idx = LEVELS.index(card["max_level"][str(lb)])
    lines = []
    for eid, vals in card["effects"].items():
        v = vals[idx]
        if not v:
            continue
        e = STORE.effects.get(eid, {"name": f"Effect {eid}", "symbol": None})
        unit = "%" if e.get("symbol") == "percent" else ""
        lines.append(f"{e['name']}: **{v}{unit}**")
    return lines


def unique_line(card: dict) -> str | None:
    u = card.get("unique")
    if not u:
        return None
    parts = []
    for e in u.get("effects", []):
        info = STORE.effects.get(str(e["type"]), {"name": f"Effect {e['type']}", "symbol": None})
        unit = "%" if info.get("symbol") == "percent" else ""
        parts.append(f"{info['name']} {e['value']}{unit}")
    return f"**Unique effect (Lv{u.get('level')}):** " + ", ".join(parts)


def card_view(server: str, cid: int, lb: int = 4, shared: bool = False, tab: str = "ef",
              page: int = 0) -> ui.LayoutView:
    sd = STORE[server]
    c = sd.supports[cid]
    if tab == "ev":
        return card_events_view(server, cid, lb, page, shared)
    head = (f"## {c['name']}\n**{c['title']}**\n{c['rarity']} · {c['type'].title()} · "
            f"{c['obtained'].replace('_', ' ')} · released {c['release'] or '—'}")
    lvl = c["max_level"][str(lb)]
    body = f"**Effects at {LB_LABEL[lb]} (Lv{lvl})**\n" + ("\n".join(effect_lines(c, lb)) or "—")
    u = unique_line(c)
    if u:
        body += "\n" + u
    body += (f"\n\n**Hint skills:** {names(sd, c['hint_skills'])}"
             f"\n**Event skills:** {names(sd, c['event_skills'])}")
    cont = ui.Container(section(head, asset(f"supports/{cid}.png")), ui.Separator(),
                        ui.TextDisplay(body), accent_colour=TYPE_COLOR.get(c["type"], 0x7F8C8D))
    full = asset(f"supports/full/{cid}.png")
    if full:
        cont.add_item(ui.MediaGallery(discord.MediaGalleryItem(full)))
    cont.add_item(lb_row(f"C|{server}|{cid}", "", lb))
    cont.add_item(ui.ActionRow(nav(f"C|{server}|{cid}|{lb}|ev|0", "Events", emoji="📅")))
    for item in share_row(f"C|{server}|{cid}|{lb}", shared):
        cont.add_item(item)
    cont.add_item(footer(server))
    return wrap(cont)


def card_events_view(server: str, cid: int, lb: int, page: int, shared: bool) -> ui.LayoutView:
    c = STORE[server].supports[cid]
    key = norm(c["name"])
    ev = STORE.events_supports.get(key, {})
    pages = event_pages(ev)
    page = min(page, len(pages) - 1)
    head = (f"## {c['name']} — events\n**{c['title']}** {c['rarity']}\n"
            f"-# Events of every {c['name']} card are listed together")
    cont = ui.Container(section(head, asset(f"supports/{cid}.png")), ui.Separator(),
                        ui.TextDisplay(pages[page] + "\n" + EV_SOURCE),
                        accent_colour=TYPE_COLOR.get(c["type"], 0x7F8C8D))
    if len(pages) > 1:
        cont.add_item(page_row(f"C|{server}|{cid}|{lb}|ev", page, len(pages)))
    cont.add_item(ui.ActionRow(nav(f"C|{server}|{cid}|{lb}|ef|0", "Effects", emoji="📈")))
    for item in share_row(f"C|{server}|{cid}|{lb}|ev|{page}", shared):
        cont.add_item(item)
    cont.add_item(footer(server))
    return wrap(cont)


# ------------------------------------------------------------------ /skill
def skill_view(server: str, sid: int, details: bool = False, shared: bool = False) -> ui.LayoutView:
    sd = STORE[server]
    s = sd.skills[sid]
    cost = f" · {s['cost']} SP" if s.get("cost") else ""
    head = f"## {s['name']}\n{s['name_jp']}\n**{s['rarity']}**{cost}"
    eff = []
    for g in s["groups"]:
        dur = f" for {g['duration']:g}s (scaled by race distance)" if g["duration"] > 0 else ""
        eff.append("• " + ", ".join(g["effects"]) + dur)
    body = f"{s['desc']}\n\n**Effect**\n" + "\n".join(eff)
    if s["tags"]:
        body += "\n**Tags:** " + ", ".join(s["tags"])
    outfits = [sd.outfits[i] for i in s["chars"] + s["chars_event"] if i in sd.outfits]
    cards = [sd.supports[i] for i in s["supports_hint"] + s["supports_event"] if i in sd.supports]
    if outfits:
        body += "\n**Uma:** " + ", ".join(sorted({f"{o['name']} {o['title']}" for o in outfits}))[:900]
    if cards:
        body += "\n**Support cards:** " + ", ".join(sorted({f"{c['name']} {c['title']}" for c in cards}))[:900]
    if details:
        raw = "\n".join(f"pre: {g['precondition']}\nif:  {g['condition']}" if g["precondition"]
                        else f"if:  {g['condition']}" for g in s["groups"])
        body += f"\n**Raw conditions** (`&` = and, `@` = or)\n```\n{raw[:1500]}\n```"
    cont = ui.Container(section(head, asset(f"skills/{s['icon']}.png")), ui.Separator(),
                        ui.TextDisplay(body), accent_colour=RARITY_COLOR.get(s["rarity"], 0x7F8C8D),)
    cont.add_item(ui.ActionRow(nav(f"S|{server}|{sid}|{0 if details else 1}",
                                   "Hide conditions" if details else "Show conditions", emoji="🔎")))
    for item in share_row(f"S|{server}|{sid}|{1 if details else 0}", shared):
        cont.add_item(item)
    cont.add_item(footer(server))
    return wrap(cont)


# ------------------------------------------------------------------ /compare
def compare_cards_view(server: str, ids: list[int], lb: int, shared: bool = False) -> ui.LayoutView:
    sd = STORE[server]
    cards = [sd.supports[i] for i in ids]
    gallery = [discord.MediaGalleryItem(u) for u in (asset(f"supports/full/{i}.png") for i in ids) if u]
    title = " vs ".join(f"**{c['name']}** {c['title']}" for c in cards)
    eids = []
    for c in cards:
        eids += [e for e in c["effects"] if e not in eids]
    w = 26
    lines = ["Effect".ljust(w) + "".join(f"#{n + 1}".rjust(7) for n in range(len(cards)))]
    for eid in eids:
        vals = [c["effects"].get(eid, [0] * 11)[LEVELS.index(c["max_level"][str(lb)])] for c in cards]
        if not any(vals):
            continue
        name = STORE.effects.get(eid, {"name": eid})["name"][:w - 1]
        best = max(vals)
        lines.append(name.ljust(w) + "".join((f"{v}*" if v == best and vals.count(best) < len(vals)
                                              else f"{v} ").rjust(7) for v in vals))
    uniq = "\n".join(f"#{n + 1} " + (unique_line(c) or "no unique effect") for n, c in enumerate(cards))
    cont = ui.Container(ui.TextDisplay(f"## Compare at {LB_LABEL[lb]}\n{title}"))
    if gallery:
        cont.add_item(ui.MediaGallery(*gallery))
    cont.add_item(ui.TextDisplay("```\n" + "\n".join(lines) + "\n```" + "-# * = best\n" + uniq))
    idstr = ",".join(map(str, ids))
    cont.add_item(ui.ActionRow(*[nav(f"CC|{server}|{i}|{idstr}", LB_LABEL[i], i == lb) for i in range(5)]))
    for item in share_row(f"CC|{server}|{lb}|{idstr}", shared):
        cont.add_item(item)
    cont.add_item(footer(server))
    return wrap(cont)


def compare_umas_view(server: str, ids: list[int], shared: bool = False) -> ui.LayoutView:
    sd = STORE[server]
    os_ = [sd.outfits[i] for i in ids]
    gallery = [discord.MediaGalleryItem(u) for u in (asset(f"outfits/{i}.png") for i in ids) if u]
    title = " vs ".join(f"{emojis.of(o['id'])} **{o['name']}** {o['title']}" for o in os_)
    keys = [k for _, ks in APT_ROWS for k in ks]
    lines = ["".ljust(13) + "".join(f"#{n + 1}".rjust(5) for n in range(len(os_)))]
    lines += [k.ljust(13) + "".join(o["aptitude"][k].rjust(5) for o in os_) for k in keys]
    lines.append("")
    for n, sname in enumerate(STAT_NAMES):
        lines.append(f"{sname} 5★".ljust(13) + "".join(str((o["stats"].get("5") or [0] * 5)[n]).rjust(5) for o in os_))
    for n, sname in enumerate(STAT_NAMES):
        lines.append(f"{sname} growth".ljust(13)
                     + "".join(f"{(o.get('stat_bonus') or [0] * 5)[n]}%".rjust(5) for o in os_))
    uniq = "\n".join(f"#{n + 1} unique: {names(sd, o['skills_unique'])}" for n, o in enumerate(os_))
    cont = ui.Container(ui.TextDisplay(f"## Compare\n{title}"))
    if gallery:
        cont.add_item(ui.MediaGallery(*gallery))
    cont.add_item(ui.TextDisplay("```\n" + "\n".join(lines) + "\n```" + uniq))
    for item in share_row(f"CU|{server}|{','.join(map(str, ids))}", shared):
        cont.add_item(item)
    cont.add_item(footer(server))
    return wrap(cont)


# ------------------------------------------------------------------ /race
GRADE_ORDER = ["G1", "G2", "G3", "OP", "Pre-OP"]


def find_races(server: str, name: str, dist: str, terr: str, grade: str, track: str) -> list[dict]:
    rows, seen = [], set()
    for r in STORE[server].races:
        if name and name.lower() not in r["name"].lower():
            continue
        if dist and r["distance_type"] != dist:
            continue
        if terr and r["terrain"] != terr:
            continue
        if grade and r["grade"] != grade:
            continue
        if track and r["track"].lower() != track.lower():
            continue
        key = (r["name"], r["track"], r["distance"])
        if key not in seen:  # same race appears once per in-game year
            seen.add(key)
            rows.append(r)
    rows.sort(key=lambda r: (GRADE_ORDER.index(r["grade"]) if r["grade"] in GRADE_ORDER else 9, r["name"]))
    return rows


def race_line(r: dict) -> str:
    extra = " ".join(x for x in (r["direction"], r["course"]) if x)
    return (f"**{r['name']}** · {r['grade']} · {r['track']} {r['terrain']} {r['distance']}m "
            f"({r['distance_type']}) · {extra} · {r['season']}")


def race_search_view(server: str, name: str = "", dist: str = "", terr: str = "", grade: str = "",
                     track: str = "", shared: bool = False) -> ui.LayoutView:
    rows = find_races(server, name, dist, terr, grade, track)
    title = "Race" if len(rows) == 1 else f"Races ({len(rows)})"
    cont = ui.Container(ui.TextDisplay(f"## {title}"), accent_colour=0x3FCF8E)
    if len(rows) == 1:
        r = rows[0]
        img = asset(f"races/{r['banner']}.png") if r.get("banner") else None
        if img:
            cont.add_item(ui.MediaGallery(discord.MediaGalleryItem(img)))
        cont.add_item(ui.TextDisplay(f"{race_line(r)}\n{r['name_jp']} · {r['time']} · {r['entries']} runners"))
    else:
        text = "\n".join(race_line(r) for r in rows[:25])
        if len(rows) > 25:
            text += f"\n-# … and {len(rows) - 25} more, narrow the filters"
        cont.add_item(ui.TextDisplay(text or "No race matches these filters."))
    for item in share_row(f"R|{server}|{name[:30]}|{dist}|{terr}|{grade}|{track}", shared):
        cont.add_item(item)
    cont.add_item(footer(server))
    return wrap(cont)
