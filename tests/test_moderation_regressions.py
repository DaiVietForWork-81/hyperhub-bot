from datetime import datetime, timedelta, timezone
import os
import runpy
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
import pytest_asyncio

from config.settings import Settings
from database.database import Database
from database.moderation import ModerationRepository
from services.ban_scheduler import BanScheduler


def test_permissions_module_imports():
    from typing import get_type_hints
    from utils.permissions import has_mod_permission, in_change_channel

    assert not has_mod_permission(None, SimpleNamespace())
    assert get_type_hints(in_change_channel)


def test_moderation_settings_exist():
    settings = Settings(_env_file=None)
    assert isinstance(settings.credit, str)
    assert 0 <= settings.batch_delay_seconds <= 10


@pytest.mark.parametrize('value, expected', [('bad', 0.5), ('nan', 0.5), ('50', 10), ('-1', 0)])
def test_lightweight_settings_delay_is_safe(value, expected):
    with patch.dict(sys.modules, {'pydantic': None, 'pydantic_settings': None}), patch.dict(os.environ, {'BATCH_DELAY_SECONDS': value}):
        module = runpy.run_path(str(Path(__file__).resolve().parents[1] / 'config/settings.py'))
        assert module['settings'].batch_delay_seconds == expected


@pytest_asyncio.fixture
async def moderation(tmp_path):
    db = Database(str(tmp_path / 'moderation.db'))
    await db.connect()
    try:
        yield ModerationRepository(db)
    finally:
        await db.close()


async def schedule(repo, guild_id=10, target_id=20):
    now = datetime.now(timezone.utc)
    entry_id = await repo.schedule_unban(
        target_id, 'test member', guild_id, 30, 'test mod', 'test',
        now.isoformat(), (now + timedelta(hours=1)).isoformat(),
    )
    return dict(await repo.db.fetchone('SELECT * FROM scheduled_unbans WHERE id = ?', entry_id))


@pytest.mark.asyncio
async def test_old_timer_cannot_unban_a_new_ban(moderation):
    old = await schedule(moderation)
    other_guild = await schedule(moderation, guild_id=11)
    await moderation.remove_scheduled_unbans(10, 20)
    newer = await schedule(moderation)
    guild = SimpleNamespace(unban=AsyncMock(), name='test guild')
    scheduler = BanScheduler(SimpleNamespace(get_guild=lambda _: guild), moderation)
    await scheduler._unban(old)
    guild.unban.assert_not_awaited()
    assert await moderation.get_scheduled_unban(newer['id'])
    assert await moderation.get_scheduled_unban(other_guild['id'])
    await scheduler._unban(newer)
    guild.unban.assert_awaited_once()
    assert await moderation.get_scheduled_unban(newer['id']) is None


@pytest.mark.asyncio
async def test_manual_unban_clears_schedules(moderation):
    from cogs.moderation import Moderation

    await schedule(moderation)
    guild = SimpleNamespace(fetch_ban=AsyncMock(return_value=SimpleNamespace(user=SimpleNamespace(id=20))), unban=AsyncMock())
    interaction = SimpleNamespace(
        guild=guild, guild_id=10,
        user=SimpleNamespace(id=30, mention='<@30>'),
        response=SimpleNamespace(defer=AsyncMock()),
        followup=SimpleNamespace(send=AsyncMock()),
    )
    cog = Moderation(SimpleNamespace(settings=Settings(_env_file=None), moderation=moderation))
    with patch('cogs.moderation.mod_permission_gate', AsyncMock(return_value=True)), patch('cogs.moderation.embeds.send_log', AsyncMock()):
        await Moderation.unban.callback(cog, interaction, '20', 'test')
    guild.unban.assert_awaited_once()
    assert await moderation.get_scheduled_unbans() == []


@pytest.mark.asyncio
async def test_log_cleanup_preserves_active_schedules(moderation):
    await schedule(moderation)
    await moderation.log_mute(20, 'member', 30, 'mod', 'test', 60)
    await moderation.db.execute("UPDATE mute_logs SET timestamp = '2000-01-01T00:00:00+00:00'")
    await moderation.cleanup_old_records(days=30)
    assert await moderation.get_mute_logs() == []
    assert len(await moderation.get_scheduled_unbans()) == 1


@pytest.mark.asyncio
async def test_scheduler_keeps_failed_unban(moderation):
    row = await schedule(moderation)
    guild = SimpleNamespace(unban=AsyncMock(side_effect=RuntimeError('offline')), name='test')
    scheduler = BanScheduler(SimpleNamespace(get_guild=lambda _: guild), moderation)
    await scheduler._unban(row)
    assert await moderation.get_scheduled_unban(row['id'])


@pytest.mark.asyncio
async def test_scheduler_retries_transient_failure(moderation):
    row = await schedule(moderation)
    guild = SimpleNamespace(unban=AsyncMock(side_effect=[RuntimeError('offline'), None]), name='test')
    scheduler = BanScheduler(SimpleNamespace(get_guild=lambda _: guild), moderation)
    with patch('services.ban_scheduler.asyncio.sleep', AsyncMock()) as sleep:
        await scheduler._schedule_unban(0, row)
    assert guild.unban.await_count == 2
    sleep.assert_any_await(30)
    assert await moderation.get_scheduled_unban(row['id']) is None
