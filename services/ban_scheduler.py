from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone

import discord

from database.moderation import ModerationRepository

log = logging.getLogger(__name__)


class BanScheduler:
    def __init__(self, bot: discord.Client, moderation: ModerationRepository):
        self.bot = bot
        self.moderation = moderation
        self._tasks: set[asyncio.Task] = set()

    async def start(self) -> None:
        await self.bot.wait_until_ready()

        rows = await self.moderation.get_scheduled_unbans()
        for row in rows:
            await self.schedule_ban(dict(row))

        if rows:
            log.info(
                "Scheduler loaded %s scheduled unbans, %s pending",
                len(rows), len(self._tasks),
            )

    async def schedule_ban(self, ban_data: dict) -> None:
        end_time = datetime.fromisoformat(ban_data["end_time"])
        now = datetime.now(timezone.utc)
        delay = (end_time - now).total_seconds()

        task = asyncio.create_task(self._schedule_unban(max(0, delay), ban_data))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def _schedule_unban(self, delay: float, ban_data: dict) -> None:
        await asyncio.sleep(delay)
        retry_delay = 30
        while await self.moderation.get_scheduled_unban(ban_data["id"]):
            await self._unban(ban_data)
            if not await self.moderation.get_scheduled_unban(ban_data["id"]):
                return
            await asyncio.sleep(retry_delay)
            retry_delay = min(retry_delay * 2, 300)

    async def _unban(self, ban_data: dict) -> None:
        # Manual unban or a newer ban invalidates the old timer, including after restart.
        if not await self.moderation.get_scheduled_unban(ban_data["id"]):
            return
        guild = self.bot.get_guild(int(ban_data["guild_id"]))

        if guild:
            try:
                user = discord.Object(id=int(ban_data["target_id"]))
                await guild.unban(user, reason="Temporary ban expired")
                log.info(
                    "Auto-unbanned %s (ID: %s) in %s",
                    ban_data["target_name"], ban_data["target_id"], guild.name,
                )
            except discord.NotFound:
                log.info("User %s already unbanned", ban_data["target_id"])
            except discord.Forbidden as exc:
                log.error("Missing permission to unban %s: %s", ban_data["target_id"], exc)
                return
            except Exception:
                log.exception("Failed to auto-unban %s", ban_data["target_id"])
                return
        else:
            log.warning(
                "Guild %s not found, keeping unban schedule", ban_data["guild_id"]
            )
            return

        await self.moderation.remove_scheduled_unban(ban_data["id"])

    async def cancel_all(self) -> None:
        tasks = tuple(self._tasks)
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        self._tasks.clear()
