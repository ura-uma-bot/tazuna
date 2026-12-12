"""Tazuna — Uma Musume lookups + club tournament tools."""
import asyncio
import logging
import os

import discord
from discord import app_commands

import deck
import emojis
import posts
import standings
import views
from data import ROOT, Store, search

log = logging.getLogger("tazuna")
store = Store()
views.STORE = store

intents = discord.Intents.none()
intents.guilds = True
PULL_EVERY = 6 * 3600  # seconds


async def git(*args: str) -> str:
    proc = await asyncio.create_subprocess_exec("git", "-C", str(ROOT), *args,
                                                stdout=asyncio.subprocess.PIPE,
                                                stderr=asyncio.subprocess.STDOUT)
    out, _ = await proc.communicate()
    if proc.returncode:
        raise RuntimeError(out.decode(errors="replace").strip())
    return out.decode().strip()


async def auto_update():
    """Pull the data the daily GitHub Action commits and reload it in memory."""
    while True:
        await asyncio.sleep(PULL_EVERY)
        try:
            before = await git("rev-parse", "HEAD")
            await git("pull", "--ff-only", "-q")
            after = await git("rev-parse", "HEAD")
            if before != after:
                store.reload()
                await emojis.sync(client, store["jp"].outfits)
                log.info("data updated %s -> %s (%s)", before[:7], after[:7], store.meta["updated"])
        except Exception:
            log.exception("auto update failed")


class Bot(discord.Client):
    async def setup_hook(self):
        self.add_dynamic_items(views.Act, deck.Edit, deck.Pick)  # persistent buttons
        asyncio.create_task(auto_update())
        asyncio.create_task(posts.run_schedule(self))


client = Bot(intents=intents)
tree = app_commands.CommandTree(client)

SERVER_CHOICES = [app_commands.Choice(name="Global", value="global"),
                  app_commands.Choice(name="JP", value="jp")]
LB_CHOICES = [app_commands.Choice(name=n, value=i) for i, n in enumerate(views.LB_LABEL)]


def srv(ns) -> str:
    v = getattr(ns, "server", None)
    return getattr(v, "value", v) or "global"


def to_choices(rows) -> list[app_commands.Choice]:
    return [app_commands.Choice(name=label[:100], value=str(i)) for i, label in rows]


async def ac_outfit(inter: discord.Interaction, current: str):
    sd = store[srv(inter.namespace)]
    return to_choices(search(sd.outfits, sd.outfit_label, current))


async def ac_card(inter: discord.Interaction, current: str):
    sd = store[srv(inter.namespace)]
    return to_choices(search(sd.supports, sd.support_label, current))


async def ac_skill(inter: discord.Interaction, current: str):
    sd = store[srv(inter.namespace)]
    return to_choices(search(sd.skills, lambda s: f"{s['name']} ({s['rarity']})", current))


async def ac_race(inter: discord.Interaction, current: str):
    sd = store[srv(inter.namespace)]
    names = {r["name"] for r in sd.races}
    rows = search({n: n for n in names}, lambda n: n, current)
    return [app_commands.Choice(name=n[:100], value=n[:100]) for _, n in rows]


# One private window per user and channel: a new command replaces the previous one.
_last: dict[tuple[int, int], tuple[discord.Interaction, float]] = {}
TOKEN_LIFETIME = 14 * 60  # interaction tokens expire after 15 minutes


async def reply(inter: discord.Interaction, view) -> None:
    key = (inter.user.id, inter.channel_id or 0)
    prev = _last.get(key)
    await inter.response.send_message(view=view, ephemeral=True)
    now = asyncio.get_running_loop().time()
    _last[key] = (inter, now)
    if prev and now - prev[1] < TOKEN_LIFETIME:
        try:
            await prev[0].delete_original_response()
        except discord.HTTPException:
            pass  # already dismissed by the user


def parse_id(value: str, table: dict):
    try:
        i = int(value)
    except ValueError:
        return None
    return i if i in table else None


async def not_found(inter: discord.Interaction, what: str):
    await inter.response.send_message(f"Couldn't find that {what}. Pick an entry from the suggestions.",
                                      ephemeral=True)


# ------------------------------------------------------------------ lookups
@tree.command(name="uma", description="Trainee (Uma) outfit info")
@app_commands.describe(name="Uma / outfit", server="Game server")
@app_commands.autocomplete(name=ac_outfit)
@app_commands.choices(server=SERVER_CHOICES)
async def cmd_uma(inter: discord.Interaction, server: app_commands.Choice[str], name: str):
    s = srv(inter.namespace)
    oid = parse_id(name, store[s].outfits)
    if oid is None:
        return await not_found(inter, "Uma")
    await reply(inter, views.outfit_view(s, oid))


@tree.command(name="card", description="Support card info")
@app_commands.describe(name="Support card", lb="Limit break (default MLB)", server="Game server")
@app_commands.autocomplete(name=ac_card)
@app_commands.choices(lb=LB_CHOICES, server=SERVER_CHOICES)
async def cmd_card(inter: discord.Interaction, server: app_commands.Choice[str], name: str, lb: app_commands.Choice[int] | None = None):
    s = srv(inter.namespace)
    cid = parse_id(name, store[s].supports)
    if cid is None:
        return await not_found(inter, "support card")
    await reply(inter, views.card_view(s, cid, lb.value if lb else 4))


@tree.command(name="skill", description="Skill info")
@app_commands.describe(name="Skill", server="Game server")
@app_commands.autocomplete(name=ac_skill)
@app_commands.choices(server=SERVER_CHOICES)
async def cmd_skill(inter: discord.Interaction, server: app_commands.Choice[str], name: str):
    s = srv(inter.namespace)
    sid = parse_id(name, store[s].skills)
    if sid is None:
        return await not_found(inter, "skill")
    await reply(inter, views.skill_view(s, sid))


compare = app_commands.Group(name="compare", description="Compare cards or Umas side by side")


@compare.command(name="cards", description="Compare 2-3 support cards")
@app_commands.autocomplete(card1=ac_card, card2=ac_card, card3=ac_card)
@app_commands.choices(lb=LB_CHOICES, server=SERVER_CHOICES)
async def cmd_compare_cards(inter: discord.Interaction, server: app_commands.Choice[str], card1: str, card2: str, card3: str | None = None,
                            lb: app_commands.Choice[int] | None = None):
    s = srv(inter.namespace)
    ids = [parse_id(x, store[s].supports) for x in (card1, card2, card3) if x]
    if None in ids:
        return await not_found(inter, "support card")
    await reply(inter, views.compare_cards_view(s, ids, lb.value if lb else 4))


@compare.command(name="umas", description="Compare 2-3 Uma outfits")
@app_commands.autocomplete(uma1=ac_outfit, uma2=ac_outfit, uma3=ac_outfit)
@app_commands.choices(server=SERVER_CHOICES)
async def cmd_compare_umas(inter: discord.Interaction, server: app_commands.Choice[str], uma1: str, uma2: str, uma3: str | None = None):
    s = srv(inter.namespace)
    ids = [parse_id(x, store[s].outfits) for x in (uma1, uma2, uma3) if x]
    if None in ids:
        return await not_found(inter, "Uma")
    await reply(inter, views.compare_umas_view(s, ids))


tree.add_command(compare)

DIST = [app_commands.Choice(name=n, value=n) for n in ("Sprint", "Mile", "Medium", "Long")]
TERR = [app_commands.Choice(name=n, value=n) for n in ("Turf", "Dirt")]
GRADE = [app_commands.Choice(name=n, value=n) for n in ("G1", "G2", "G3", "OP", "Pre-OP")]


async def ac_track(inter: discord.Interaction, current: str):
    tracks = sorted({r["track"] for r in store[srv(inter.namespace)].races})
    return [app_commands.Choice(name=t, value=t) for t in tracks if current.lower() in t.lower()][:25]


@tree.command(name="race", description="Search races")
@app_commands.describe(name="Race name", distance="Distance type", terrain="Turf/Dirt",
                       track="Racecourse", grade="Grade", server="Game server")
@app_commands.autocomplete(name=ac_race, track=ac_track)
@app_commands.choices(distance=DIST, terrain=TERR, grade=GRADE, server=SERVER_CHOICES)
async def cmd_race(inter: discord.Interaction, server: app_commands.Choice[str], name: str | None = None,
                   distance: app_commands.Choice[str] | None = None,
                   terrain: app_commands.Choice[str] | None = None, track: str | None = None,
                   grade: app_commands.Choice[str] | None = None):
    s = srv(inter.namespace)
    await reply(inter, views.race_search_view(
        s, name or "", distance.value if distance else "", terrain.value if terrain else "",
        grade.value if grade else "", track or ""))


# ------------------------------------------------------------------ tournament
@tree.command(name="deck", description="Tournament: build your decks (Deck 1-3) and share them")
@app_commands.describe(slot="Deck to open (default Deck 1)")
@app_commands.choices(slot=[app_commands.Choice(name=f"Deck {i}", value=i) for i in (1, 2, 3)])
async def cmd_deck(inter: discord.Interaction, slot: app_commands.Choice[int] | None = None):
    await reply(inter, deck.panel(inter.user, slot.value if slot else 1))


@tree.command(name="standings", description="Tournament standings")
async def cmd_standings(inter: discord.Interaction):
    await reply(inter, standings.view())


async def ac_post(inter: discord.Interaction, current: str):
    return [app_commands.Choice(name=n, value=n) for n in posts.available() if current.lower() in n.lower()][:25]


@tree.command(name="post", description="Admin: post (or update) a set of linked messages from the server's files")
@app_commands.describe(name="File in state/posts/", fresh="Delete the old copies in this channel and post again",
                       check="Only check the bot's permissions here, post nothing",
                       at="Post later: 22:00, 2026-12-12 22:00 or a Discord timestamp (server time zone)",
                       cancel="Cancel the scheduled post of this file in this channel")
@app_commands.autocomplete(name=ac_post)
@app_commands.guild_only()
async def cmd_post(inter: discord.Interaction, name: str, fresh: bool = False, check: bool = False,
                   at: str | None = None, cancel: bool = False):
    owners = {int(x) for x in os.environ.get("POST_OWNERS", "").replace(",", " ").split()}
    if inter.user.id not in owners if owners else not inter.user.guild_permissions.manage_guild:
        return await inter.response.send_message("You can't use this command.", ephemeral=True)
    if name not in posts.available():
        return await inter.response.send_message(f"No post file named `{name}`.", ephemeral=True)
    await inter.response.defer(ephemeral=True, thinking=True)
    try:
        channel = inter.channel
        if isinstance(channel, discord.Thread):  # run inside the rules thread = work on its channel
            channel = channel.parent
        if not isinstance(channel, (discord.TextChannel,)):
            return await inter.followup.send("Run this in a normal text channel (it opens a thread).", ephemeral=True)
        lacking = posts.missing_perms(channel)
        kind = "announcement channel" if channel.is_news() else "channel"
        if not check and not fresh:  # only replacing an old post needs to delete a thread
            lacking = [x for x in lacking if not x.startswith("Manage Threads")]
        if cancel:
            done = posts.cancel(channel.id, name)
            return await inter.followup.send("Scheduled post cancelled." if done else "Nothing was scheduled here.",
                                             ephemeral=True)
        if check or lacking:
            ok = f"✅ I have every permission I need in this {kind}."
            bad = f"❌ Missing in this {kind}:\n" + "\n".join(f"• {x}" for x in lacking)
            return await inter.followup.send(bad if lacking else ok, ephemeral=True)
        if at:
            when = posts.parse_when(at, float(os.environ.get("POST_TZ", "7")))
            if not when:
                return await inter.followup.send("I couldn't read that time. Try `22:00` or `2026-12-12 22:00`.",
                                                 ephemeral=True)
            posts.schedule(channel.id, name, fresh, when, inter.user.id)
            return await inter.followup.send(f"⏰ `{name}` will be posted here <t:{when}:F> (<t:{when}:R>). "
                                             f"I'll DM you the result.", ephemeral=True)
        msg = await posts.publish(channel, name, fresh)
    except discord.HTTPException as e:
        msg = f"Discord refused: {e}"
    await inter.followup.send(msg, ephemeral=True)


@tree.command(name="about", description="About Tazuna")
async def cmd_about(inter: discord.Interaction):
    await inter.response.send_message(
        f"Tazuna — Uma Musume lookups (cached from GameTora) and tournament tools.\n"
        f"Data updated: {store.meta['updated']}", ephemeral=True)


# Commands are registered per guild (they show up instantly; global ones can take
# up to an hour). Keep the definitions aside and leave the global scope empty.
COMMANDS = tree.get_commands()
tree.clear_commands(guild=None)
_synced: set[int] = set()


async def sync_guild(guild: discord.abc.Snowflake) -> None:
    for cmd in COMMANDS:
        tree.add_command(cmd, guild=guild, override=True)
    await tree.sync(guild=guild)
    _synced.add(guild.id)


@client.event
async def on_ready():
    if not emojis.EMOJI:
        asyncio.create_task(emojis.sync(client, store["jp"].outfits))
    if not _synced:
        await tree.sync()  # wipe any global copies from earlier versions
    for g in client.guilds:
        if g.id not in _synced:
            await sync_guild(g)
    log.info("logged in as %s, synced %d guild(s)", client.user, len(_synced))


@client.event
async def on_guild_join(guild: discord.Guild):
    await sync_guild(guild)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    client.run(os.environ["DISCORD_TOKEN"], log_handler=None)
