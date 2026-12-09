"""Tournament deck registration.

The bot does NOT validate rules. It stores what the player enters, computes the SSR
points of each deck on its own, and shows a clean card the player screenshots/shares.

/deck opens a private panel: Deck 1/2/3 tabs, Set Uma / Add card (modals with a name
search, then a picker if several match), Remove, Clear, Share.
"""
import json
import re
import threading

import discord
from discord import ui

import emojis
import views
from data import Store, asset, search
import tour
from tour import STATE
from views import LB_LABEL, color_of, nav, section, share_row, wrap

DECKS_FILE = STATE / "decks.json"
_lock = threading.Lock()


def _load() -> dict:
    if DECKS_FILE.exists():
        return json.loads(DECKS_FILE.read_text(encoding="utf-8"))
    return {}


def get(user_id: int, slot: int) -> dict:
    d = _load().get(str(user_id), {}).get(str(slot)) or {"outfit": None, "cards": [None] * 6}
    d.setdefault("server", "global")
    return d


def server_data(d: dict):
    return views.STORE[d.get("server", "global")]


def save(user_id: int, slot: int, deck: dict) -> None:
    with _lock:
        STATE.mkdir(parents=True, exist_ok=True)
        allp = _load()
        allp.setdefault(str(user_id), {})[str(slot)] = deck
        tmp = DECKS_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(allp, indent=1), encoding="utf-8")
        tmp.replace(DECKS_FILE)


def card_points(card: dict, lb: int) -> int:
    if card["rarity"] != "SSR":
        return 0
    return 1 if card["free"] else lb + 1


# ------------------------------------------------------------------ the deck card itself
def heading(slot: int) -> str:
    name = tour.title()
    return f"{name} — Deck {slot}" if name else f"Deck {slot}"


def deck_container(store: Store, user_id: int, user_name: str | None, slot: int, deck: dict) -> ui.Container:
    sd = store[deck.get("server", "global")]
    o = sd.outfits.get(deck["outfit"]) if deck["outfit"] else None
    who = f"<@{user_id}>" + (f" (`{user_name}`)" if user_name else "")
    total = 0
    rows = []
    for pos, entry in enumerate(deck["cards"], 1):
        if not entry:
            rows.append(ui.TextDisplay(f"`{pos}` — *empty*"))
            continue
        cid, lb = entry
        c = sd.supports.get(cid)
        if not c:
            rows.append(ui.TextDisplay(f"`{pos}` — unknown card {cid}"))
            continue
        pts = card_points(c, lb)
        total += pts
        tag = "Free" if c["free"] and c["rarity"] == "SSR" else LB_LABEL[lb]
        text = (f"`{pos}` **{c['name']}** {c['title']}\n{c['rarity']} · {c['type'].title()} · "
                f"{tag} · **{pts} pt{'s' if pts != 1 else ''}**")
        rows.append(section(text, asset(f"supports/{cid}.png")))
    if o:
        head = (f"## {heading(slot)}\nPlayer: {who}\n"
                f"{emojis.of(o['id'])} **{o['name']}** {o['title']} · {o.get('version', 'Original')} {'★' * o['rarity']}")
        bonus = {1: 10, 2: 5}.get(o["rarity"])
        if bonus:
            head += f"\n-# {o['rarity']}★ outfit: +{bonus} bonus SSR points for this deck"
        top = section(head, asset(f"outfits/{o['id']}.png"))
        accent = color_of(o.get("color"))
    else:
        top = ui.TextDisplay(f"## {heading(slot)}\nPlayer: {who}\n*No Uma set yet*")
        accent = 0x7F8C8D
    tag = views.SERVER_TAG[deck.get("server", "global")]
    return ui.Container(top, ui.Separator(), *rows, ui.Separator(),
                        ui.TextDisplay(f"### SSR points: {total}\n-# {tag} deck"), accent_colour=accent)


def deck_view(store: Store, user_id: int, user_name: str | None, slot: int, deck: dict,
              shared: bool = False) -> ui.LayoutView:
    """Read-only deck card (used for the public copy)."""
    cont = deck_container(store, user_id, user_name, slot, deck)
    for item in share_row(f"D|{user_id}|{slot}", shared):
        cont.add_item(item)
    return wrap(cont)


# ------------------------------------------------------------------ editing panel
def panel(user: discord.abc.Snowflake, slot: int, picker: tuple | None = None, note: str = "") -> ui.LayoutView:
    store = views.STORE
    deck = get(user.id, slot)
    cont = deck_container(store, user.id, getattr(user, "name", None), slot, deck)
    if note:
        cont.add_item(ui.TextDisplay(f"-# {note}"))
    full = all(deck["cards"])
    # Discord allows 40 components per message: keep the controls compact.
    cont.add_item(ui.ActionRow(
        *[nav(f"DK|{user.id}|{s}", f"Deck {s}", s == slot) for s in (1, 2, 3)],
        Edit(slot, "u", label="Set Uma", emoji="🐴", style=discord.ButtonStyle.primary),
        Edit(slot, "a", label="Add card", emoji="➕", style=discord.ButtonStyle.primary, disabled=full)))
    jp = deck.get("server") == "jp"
    cont.add_item(ui.ActionRow(
        Edit(slot, "c", label="Clear", emoji="🧹", style=discord.ButtonStyle.secondary),
        Edit(slot, "s", label="Switch to Global" if jp else "Switch to JP", emoji="🌐" if jp else "🇯🇵",
             style=discord.ButtonStyle.secondary),
        views.Act(f"D|{user.id}|{slot}", "tzp", label="Share in channel", emoji="📢",
                  style=discord.ButtonStyle.success)))
    if picker:
        kind, rows, lb = picker
        opts = [discord.SelectOption(label=label[:100], value=str(i)) for i, label in rows[:25]]
        ph = "Which Uma did you mean?" if kind == "u" else f"Which card did you mean? ({LB_LABEL[lb]})"
        cont.add_item(ui.ActionRow(Pick(slot, kind, lb, placeholder=ph, options=opts)))
    elif any(deck["cards"]):
        opts = []
        for pos, entry in enumerate(deck["cards"], 1):
            if entry:
                c = store[deck.get("server", "global")].supports.get(entry[0])
                label = f"{pos}. {c['name']} {c['title']}" if c else f"{pos}. card {entry[0]}"
                opts.append(discord.SelectOption(label=label[:100], value=str(pos)))
        cont.add_item(ui.ActionRow(Pick(slot, "r", placeholder="➖ Remove a card…", options=opts)))
    return wrap(cont)


def panel_for(user_id: int, slot: int) -> ui.LayoutView:
    """Rebuild from a Deck 1/2/3 tab button (panels are private, so the clicker is the owner)."""
    return panel(discord.Object(id=user_id), slot)


class Edit(ui.DynamicItem[ui.Button], template=r"dke\|(?P<slot>\d)\|(?P<act>[uacs])"):
    def __init__(self, slot: int, act: str, **kw):
        super().__init__(ui.Button(custom_id=f"dke|{slot}|{act}", **kw))
        self.slot, self.act = slot, act

    @classmethod
    async def from_custom_id(cls, interaction, item, match: re.Match):
        return cls(int(match["slot"]), match["act"])

    async def callback(self, inter: discord.Interaction):
        if self.act == "u":
            await inter.response.send_modal(UmaModal(self.slot))
        elif self.act == "a":
            await inter.response.send_modal(CardModal(self.slot))
        elif self.act == "s":
            d = get(inter.user.id, self.slot)
            d["server"] = "global" if d["server"] == "jp" else "jp"
            save(inter.user.id, self.slot, d)
            note = f"Deck now uses {views.SERVER_TAG[d['server']]} data."
            await inter.response.edit_message(view=panel(inter.user, self.slot, note=note))
        else:
            d = get(inter.user.id, self.slot)
            save(inter.user.id, self.slot, {"server": d["server"], "outfit": None, "cards": [None] * 6})
            await inter.response.edit_message(view=panel(inter.user, self.slot, note="Deck cleared."))


class Pick(ui.DynamicItem[ui.Select], template=r"dkp\|(?P<slot>\d)\|(?P<kind>[uar])\|(?P<lb>\d)"):
    def __init__(self, slot: int, kind: str, lb: int = 4, **kw):
        super().__init__(ui.Select(custom_id=f"dkp|{slot}|{kind}|{lb}", **kw))
        self.slot, self.kind, self.lb = slot, kind, lb

    @classmethod
    async def from_custom_id(cls, interaction, item, match: re.Match):
        return cls(int(match["slot"]), match["kind"], int(match["lb"]))

    async def callback(self, inter: discord.Interaction):
        value = int(inter.data["values"][0])
        d = get(inter.user.id, self.slot)
        sd = server_data(d)
        if self.kind == "u":
            d["outfit"] = value
            note = f"Uma set to {sd.outfit_label(sd.outfits[value])}."
        elif self.kind == "a":
            note = add_card(d, value, self.lb)
        else:
            d["cards"][value - 1] = None
            note = f"Removed card {value}."
        save(inter.user.id, self.slot, d)
        await inter.response.edit_message(view=panel(inter.user, self.slot, note=note))


def add_card(d: dict, cid: int, lb: int) -> str:
    sd = server_data(d)
    try:
        pos = d["cards"].index(None)
    except ValueError:
        return "Deck is full (6 cards). Remove one first."
    d["cards"][pos] = [cid, lb]
    return f"Added {sd.support_label(sd.supports[cid])} {LB_LABEL[lb]} as card {pos + 1}."


def best(rows: list, query: str):
    """A single obvious match, or None if the player has to pick."""
    if len(rows) == 1:
        return rows[0][0]
    q = query.lower().strip()
    exact = [r for r in rows if r[1].lower() == q]
    return exact[0][0] if len(exact) == 1 else None


class UmaModal(ui.Modal, title="Set Uma"):
    name = ui.TextInput(label="Uma / outfit", placeholder="e.g. Rudolf, Special Week summer", max_length=80)

    def __init__(self, slot: int):
        super().__init__()
        self.slot = slot

    async def on_submit(self, inter: discord.Interaction):
        d = get(inter.user.id, self.slot)
        sd = server_data(d)
        q = str(self.name)
        rows = search(sd.outfits, sd.outfit_label, q)
        if not rows:
            return await inter.response.edit_message(view=panel(inter.user, self.slot, note=f"No Uma matches “{q}”."))
        pick = best(rows, q)
        if pick is None:
            return await inter.response.edit_message(view=panel(inter.user, self.slot, picker=("u", rows, 4)))
        d["outfit"] = pick
        save(inter.user.id, self.slot, d)
        await inter.response.edit_message(view=panel(inter.user, self.slot,
                                                     note=f"Uma set to {sd.outfit_label(sd.outfits[pick])}."))


class CardModal(ui.Modal, title="Add support card"):
    name = ui.TextInput(label="Support card", placeholder="e.g. kitasan ssr speed, fine motion", max_length=80)
    lb = ui.TextInput(label="Limit break (0-4, 4 = MLB)", default="4", max_length=3)

    def __init__(self, slot: int):
        super().__init__()
        self.slot = slot

    async def on_submit(self, inter: discord.Interaction):
        d = get(inter.user.id, self.slot)
        sd = server_data(d)
        raw = str(self.lb).strip().upper()
        lb = int(raw[0]) if raw[:1].isdigit() and int(raw[0]) <= 4 else 4
        q = str(self.name)
        rows = search(sd.supports, sd.support_label, q)
        if not rows:
            return await inter.response.edit_message(view=panel(inter.user, self.slot, note=f"No card matches “{q}”."))
        pick = best(rows, q)
        if pick is None:
            return await inter.response.edit_message(view=panel(inter.user, self.slot, picker=("a", rows, lb)))
        note = add_card(d, pick, lb)
        save(inter.user.id, self.slot, d)
        await inter.response.edit_message(view=panel(inter.user, self.slot, note=note))
