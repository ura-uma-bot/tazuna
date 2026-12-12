"""/post: the bot posts a set of linked messages (rules, announcements) from a server-only file.

Files live in state/posts/<name>.md (never in git, so unannounced rules stay private):

    First message (the overview). Links: [Scoring]({link:2})
    =====
    ## 1 Teams ...
    =====
    ## 2 Scoring ... {{Special Week}} wins ...

- Messages are separated by a line containing only "=====". Message 0 is the first one.
- {link:N} becomes the jump link of message N, so messages can point at each other.
- {{Uma name}} becomes "<chibi emoji> Uma name" (the name alone if no emoji is found).
- A line "@react <Uma name or emoji>" is not shown: the bot reacts to that message with it
  (e.g. for a vote). Several lines = several reactions.
- A message longer than Discord's 2000 characters is split at line breaks; links go to its first part.

Message 0 is posted in the channel and a thread is opened on it for messages 1..N.
Running /post again in the same channel edits the posted messages in place. With fresh:True the
old copies are deleted and everything is posted again (needed when the number of messages changes).
"""
import json
import re

import discord

import emojis
import views
from data import norm
from tour import STATE

POSTS_DIR = STATE / "posts"
RECORD = STATE / "posts.json"
SEP = re.compile(r"^=====\s*$", re.M)
LIMIT = 2000


def available() -> list[str]:
    return sorted(p.stem for p in POSTS_DIR.glob("*.md")) if POSTS_DIR.exists() else []


def _uma_emojis() -> dict[str, str]:
    """character name -> emoji of its original outfit (JP data, so every Uma is there)."""
    out = {}
    for o in sorted(views.STORE["jp"].outfits.values(), key=lambda o: o["id"]):
        key = norm(o["name"])
        if key not in out and emojis.of(o["id"]):
            out[key] = emojis.of(o["id"])
    return out


def reactions(name: str) -> dict[int, list[str]]:
    """Block number -> emojis the bot reacts with ("@react <Uma name or emoji>" lines)."""
    text = (POSTS_DIR / f"{name}.md").read_text(encoding="utf-8")
    blocks = [b for b in SEP.split(text) if b.strip()]
    table, out = _uma_emojis(), {}
    for n, b in enumerate(blocks):
        for m in re.finditer(r"^@react\s+(.+?)\s*$", b, re.M):
            v = m.group(1)
            out.setdefault(n, []).append(table.get(norm(v), v))
    return out


def render(name: str) -> tuple[list[str], list[str]]:
    """Return (raw blocks with {link:N} left in, names without an emoji)."""
    text = (POSTS_DIR / f"{name}.md").read_text(encoding="utf-8")
    blocks = [re.sub(r"^@react\s+.+\n?", "", b, flags=re.M).strip("\n") for b in SEP.split(text) if b.strip()]
    table, missing = _uma_emojis(), []

    def uma(m: re.Match) -> str:
        n = m.group(1).strip()
        e = table.get(norm(n))
        if not e:
            missing.append(n)
        return f"{e} {n}" if e else n

    return [re.sub(r"\{\{(.+?)\}\}", uma, b) for b in blocks], missing


def split(text: str) -> list[str]:
    parts, cur = [], ""
    for line in text.split("\n"):
        while len(line) > LIMIT:  # a single huge line: hard cut
            parts.append(line[:LIMIT])
            line = line[LIMIT:]
        if cur and len(cur) + 1 + len(line) > LIMIT:
            parts.append(cur)
            cur = line
        else:
            cur = f"{cur}\n{line}" if cur else line
    if cur:
        parts.append(cur)
    return parts


def _fill(block: str, urls: dict[int, str]) -> str:
    return re.sub(r"\{link:(\d+)\}", lambda m: urls.get(int(m.group(1)), "#"), block)


def _load() -> dict:
    return json.loads(RECORD.read_text()) if RECORD.exists() else {}


def _save(rec: dict) -> None:
    STATE.mkdir(parents=True, exist_ok=True)
    RECORD.write_text(json.dumps(rec, indent=1))


NEEDED = {"view_channel": "View Channel", "send_messages": "Send Messages",
          "read_message_history": "Read Message History", "create_public_threads": "Create Public Threads",
          "send_messages_in_threads": "Send Messages in Threads", "add_reactions": "Add Reactions",
          "manage_threads": "Manage Threads (to update/replace the thread later)"}


def missing_perms(channel: discord.TextChannel) -> list[str]:
    perms = channel.permissions_for(channel.guild.me)
    return [label for attr, label in NEEDED.items() if not getattr(perms, attr)]


def _thread_name(main: str) -> str:
    first = next((l for l in main.split("\n") if l.strip()), "Rules")
    title = re.sub(r"[#*_`]", "", first).strip()
    return f"{title} — full rules"[:100]


async def _fetch(where, ids: list[int]) -> list[discord.Message]:
    return [await where.fetch_message(i) for i in ids]


async def publish(channel: discord.TextChannel, name: str, fresh: bool) -> str:
    """Message 0 goes in the channel; a thread is opened on it and holds messages 1..N."""
    blocks, missing = render(name)
    # Length check with a full-size link in place of every {link:N}
    probe = [split(_fill(b, {i: "https://discord.com/channels/" + "1" * 60 for i in range(len(blocks))}))
             for b in blocks]
    shapes = [len(p) for p in probe]
    key = f"{channel.id}:{name}"
    rec = _load()
    old = rec.get(key)
    if isinstance(old, list):  # layout from before threads: always repost
        old = {"thread": None, "msgs": old}
        fresh = True
    none = discord.AllowedMentions.none()

    if old and not fresh and [len(x) for x in old["msgs"]] == shapes:
        thread = await channel.guild.fetch_channel(old["thread"])
        if getattr(thread, "archived", False):
            await thread.edit(archived=False)
        msgs = [await _fetch(channel, old["msgs"][0])] + [await _fetch(thread, ids) for ids in old["msgs"][1:]]
        action = "edited"
    else:
        if old and not fresh:
            return (f"The layout changed ({sum(map(len, old['msgs']))} → {sum(shapes)} messages). "
                    f"Run `/post {name} fresh:True` to delete the old copies and post again.")
        if old:
            try:
                if old.get("thread"):
                    await (await channel.guild.fetch_channel(old["thread"])).delete()
            except discord.HTTPException:
                pass
            for ids in old["msgs"]:
                for i in ids:
                    try:
                        await (await channel.fetch_message(i)).delete()
                    except discord.HTTPException:
                        pass
        # placeholders first; the real text (with links) is set below
        msgs, thread = [], None
        try:
            msgs.append([await channel.send("…", allowed_mentions=none) for _ in probe[0]])
            thread = await msgs[0][0].create_thread(name=_thread_name(blocks[0]), auto_archive_duration=10080)
            for parts in probe[1:]:
                msgs.append([await thread.send("…", allowed_mentions=none) for _ in parts])
        except discord.HTTPException:
            if thread:  # clean up the half-made post
                await thread.delete()
            for m in (msgs[0] if msgs else []):
                await m.delete()
            raise
        action = "posted"

    urls = {n: m[0].jump_url for n, m in enumerate(msgs)}
    for n, block in enumerate(blocks):
        parts = split(_fill(block, urls))
        parts += ["\u200b"] * (len(msgs[n]) - len(parts))  # real links are shorter than the probe
        for msg, text in zip(msgs[n], parts):
            await msg.edit(content=text, allowed_mentions=none, suppress=True)
    for n, emos in reactions(name).items():
        for e in emos:
            try:
                await msgs[n][-1].add_reaction(e)
            except discord.HTTPException:
                pass
    rec[key] = {"thread": thread.id, "msgs": [[m.id for m in ms] for ms in msgs]}
    _save(rec)
    note = f" No emoji for: {', '.join(sorted(set(missing)))}." if missing else ""
    return (f"{action.capitalize()}: overview + {len(blocks) - 1} message(s) in thread {thread.mention} "
            f"({sum(shapes)} Discord message(s)).{note}")


# ------------------------------------------------------------------ scheduled posts
SCHEDULE = STATE / "post_schedule.json"


def parse_when(text: str, tz_hours: float) -> int | None:
    """'22:00' (next one, in the server's timezone), '2026-12-12 22:00', a unix time or <t:...>."""
    import datetime as dt
    text = text.strip()
    m = re.fullmatch(r"<t:(\d+)(:\w)?>|(\d{9,11})", text)
    if m:
        return int(m.group(1) or m.group(3))
    tz = dt.timezone(dt.timedelta(hours=tz_hours))
    now = dt.datetime.now(tz)
    m = re.fullmatch(r"(?:(\d{4})-(\d{1,2})-(\d{1,2})\s+)?(\d{1,2})[:h](\d{2})", text)
    if not m:
        return None
    y, mo, d, h, mi = m.groups()
    when = now.replace(hour=int(h), minute=int(mi), second=0, microsecond=0)
    if y:
        when = when.replace(year=int(y), month=int(mo), day=int(d))
    elif when <= now:
        when += dt.timedelta(days=1)
    return int(when.timestamp())


def jobs() -> list[dict]:
    return json.loads(SCHEDULE.read_text()) if SCHEDULE.exists() else []


def _save_jobs(js: list[dict]) -> None:
    STATE.mkdir(parents=True, exist_ok=True)
    SCHEDULE.write_text(json.dumps(js, indent=1))


def schedule(channel_id: int, name: str, fresh: bool, at: int, user_id: int) -> None:
    js = [j for j in jobs() if not (j["channel"] == channel_id and j["name"] == name)]
    js.append({"channel": channel_id, "name": name, "fresh": fresh, "at": at, "user": user_id})
    _save_jobs(js)


def cancel(channel_id: int, name: str) -> bool:
    js = jobs()
    left = [j for j in js if not (j["channel"] == channel_id and j["name"] == name)]
    _save_jobs(left)
    return len(left) != len(js)


async def run_schedule(client: discord.Client) -> None:
    """Background loop: publish due jobs and DM the result to whoever scheduled them."""
    import asyncio
    import logging
    import time
    log = logging.getLogger("tazuna.posts")
    await client.wait_until_ready()
    while not client.is_closed():
        now = time.time()
        for job in [j for j in jobs() if j["at"] <= now]:
            cancel(job["channel"], job["name"])  # never run a job twice
            try:
                channel = client.get_channel(job["channel"]) or await client.fetch_channel(job["channel"])
                result = await publish(channel, job["name"], job["fresh"])
            except Exception as e:  # report anything, keep the loop alive
                result = f"Scheduled post failed: {e}"
            log.info("scheduled post %s in %s: %s", job["name"], job["channel"], result)
            try:
                user = await client.fetch_user(job["user"])
                await user.send(f"⏰ `/post {job['name']}` in <#{job['channel']}>: {result}")
            except discord.HTTPException:
                pass
        await asyncio.sleep(20)
