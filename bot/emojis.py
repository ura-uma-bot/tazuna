"""Chibi outfit emojis (assets/emoji/<outfit id>.png) as Application Emojis.

Names are readable: "special_week" for the original outfit, "special_week_summer",
"mejiro_mcqueen_anime_collab"... (max 32 chars, a number is appended on clashes).
On startup and after each data update the bot uploads missing emojis and renames
old ones (e.g. the first "u100101" style names), so new outfits need no manual work.
"""
import asyncio
import logging
import re

import discord

from data import ASSETS

log = logging.getLogger("tazuna.emoji")
EMOJI: dict[int, str] = {}  # outfit id -> "<:special_week:123...>"
_lock = asyncio.Lock()


def _slug(text: str) -> str:
    return re.sub(r"_+", "_", re.sub(r"[^a-z0-9]+", "_", text.lower())).strip("_")


def names_for(outfits: dict) -> dict[int, str]:
    """outfit id -> unique emoji name (deterministic: outfits processed by id)."""
    out, used = {}, set()
    for oid in sorted(outfits):
        o = outfits[oid]
        base = _slug(o["name"])
        version = o.get("version", "Original")
        name = base if version == "Original" else f"{base}_{_slug(version)}"
        name = name[:32].rstrip("_")
        n = 2
        while name in used:
            suffix = f"_{n}"
            name = (name[:32 - len(suffix)].rstrip("_") + suffix)
            n += 1
        used.add(name)
        out[oid] = name
    return out


async def sync(client: discord.Client, outfits: dict) -> None:
    async with _lock:
        wanted = {oid: n for oid, n in names_for(outfits).items()
                  if (ASSETS / "emoji" / f"{oid}.png").exists()}
        by_name = {e.name: e for e in await client.fetch_application_emojis()}
        # usable right away (current or legacy names) while renames/uploads run
        EMOJI.update({oid: str(by_name.get(n) or by_name[f"u{oid}"]) for oid, n in wanted.items()
                      if n in by_name or f"u{oid}" in by_name})
        renamed = uploaded = 0
        # rename legacy "u<id>" emojis instead of uploading them again
        for oid, name in wanted.items():
            old = by_name.get(f"u{oid}")
            if old and name not in by_name:
                try:
                    by_name[name] = await old.edit(name=name)
                    del by_name[f"u{oid}"]
                    renamed += 1
                except discord.HTTPException as e:
                    log.warning("could not rename u%s: %s", oid, e)
        for oid, name in wanted.items():
            if name in by_name:
                continue
            try:
                by_name[name] = await client.create_application_emoji(
                    name=name, image=(ASSETS / "emoji" / f"{oid}.png").read_bytes())
                uploaded += 1
            except discord.HTTPException as e:
                log.warning("could not upload %s: %s", name, e)
        EMOJI.clear()
        for oid, name in wanted.items():
            if name in by_name:
                EMOJI[oid] = str(by_name[name])
        log.info("emojis: %d available, %d renamed, %d uploaded", len(EMOJI), renamed, uploaded)


def of(outfit_id: int | None) -> str:
    return EMOJI.get(outfit_id, "") if outfit_id else ""


def partial(outfit_id: int) -> discord.PartialEmoji | None:
    s = EMOJI.get(outfit_id)
    return discord.PartialEmoji.from_str(s) if s else None
