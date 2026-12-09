"""Chibi outfit emojis (assets/emoji/<outfit id>.png) as Application Emojis named u<outfit id>.

On startup and after each data update the bot uploads the ones it doesn't have yet,
so new outfits get an emoji without anyone doing anything.
"""
import asyncio
import logging

import discord

from data import ASSETS

log = logging.getLogger("tazuna.emoji")
EMOJI: dict[int, str] = {}  # outfit id -> "<:u100101:123...>"
_lock = asyncio.Lock()


async def sync(client: discord.Client) -> None:
    async with _lock:
        have = {e.name: e for e in await client.fetch_application_emojis()}
        uploaded = 0
        for path in sorted((ASSETS / "emoji").glob("*.png")):
            name = f"u{path.stem}"
            if name in have:
                continue
            try:
                have[name] = await client.create_application_emoji(name=name, image=path.read_bytes())
                uploaded += 1
            except discord.HTTPException as e:
                log.warning("could not upload %s: %s", name, e)
                if e.status == 400 and "maximum" in str(e).lower():
                    break
        EMOJI.clear()
        for name, e in have.items():
            if name.startswith("u") and name[1:].isdigit():
                EMOJI[int(name[1:])] = str(e)
        log.info("emojis: %d available, %d uploaded now", len(EMOJI), uploaded)


def of(outfit_id: int | None) -> str:
    return EMOJI.get(outfit_id, "") if outfit_id else ""


def partial(outfit_id: int) -> discord.PartialEmoji | None:
    s = EMOJI.get(outfit_id)
    return discord.PartialEmoji.from_str(s) if s else None
