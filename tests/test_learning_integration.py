import json
import hashlib
import hmac
import time
import sqlite3
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
import pytest_asyncio
import discord
from aiohttp.test_utils import TestClient, TestServer

from database.database import Database
from database.moderation import ModerationRepository
from config.settings import settings
from services.api_bridge import BotAPIBridge
from services.backup_service import DatabaseBackupService, snapshot_db, zip_snapshot


@pytest_asyncio.fixture
async def backend(tmp_path, monkeypatch):
    dist = tmp_path / 'dist'
    dist.mkdir()
    (dist / 'index.html').write_text('<html>Orbit integration fixture</html>', encoding='utf8')
    monkeypatch.setenv('WEB_DIST_DIR', str(dist))
    db = Database(tmp_path / 'bot.db')
    await db.connect()
    bot = MagicMock(db=db, latency=0.01, guilds=[])
    bridge = BotAPIBridge(bot)
    async def identity(token):
        return {'id': '101' if token == 'learner-one' else '202', 'verified': True} if token in ('learner-one', 'learner-two') else None
    bridge._verify_discord_bearer_token = identity
    async with TestClient(TestServer(bridge.app)) as client:
        try:
            yield client, db
        finally:
            await db.close()


@pytest.mark.asyncio
async def test_learning_roundtrip_and_isolation(backend):
    client, db = backend
    headers = {'Authorization': 'Bearer learner-one'}
    other = {'Authorization': 'Bearer learner-two'}
    assert (await client.get('/api/health')).status == 200
    assert (await client.get('/hub')).status == 200
    assert (await client.get('/api/not-a-route')).status == 404
    assert (await client.get('/missing-file.js')).status == 404
    assert (await client.get('/api/account/me', headers={'Authorization': 'Bearer bad'})).status == 401
    assert (await client.post('/api/account/link', json={}, headers=headers)).status == 200
    account = await (await client.get('/api/account/me', headers=headers)).json()
    assert account['linked'] and str(account['account']['discord_id']) == '101'
    assert (await client.get('/api/courses/progress')).status == 401
    for payload in ({'course_id': 'derivatives', 'path_id': 'a00'}, {'course_id': 'derivatives'}):
        assert (await client.post('/api/courses/enroll', json=payload, headers=headers)).status == 200
    enrollment = await (await client.get('/api/courses/enroll', headers=headers)).json()
    assert enrollment['enrollments'][0]['path_id'] == 'a00'
    for _ in range(2):
        assert (await client.post('/api/courses/progress', json={'course_id': 'derivatives', 'lesson_id': 'one'}, headers=headers)).status == 200
    rows = await (await client.get('/api/courses/progress', headers=headers)).json()
    assert len(rows['progress']) == 1
    assert (await (await client.get('/api/courses/progress', headers=other)).json())['progress'] == []
    attempt = dict(doc_id=1, score_10=7.5, raw_earned=6, raw_max=8, correct_count=6, duration_minutes=20, attempt_key='one', details={'is_partial_key': True})
    for _ in range(2):
        response = await client.post('/api/study/exam_attempts', json=attempt, headers=headers)
        assert response.status == 200, await response.text()
    data = await (await client.get('/api/study/exam_attempts', headers=headers)).json()
    assert len(data['attempts']) == 1 and data['attempts'][0]['is_partial_key']
    assert (await client.post('/api/study/exam_attempts', json={**attempt, 'score_10': 11}, headers=headers)).status == 400
    card = dict(id='1_q1', docId=1, questionNum=1, intervalIndex=0, mistakeCount=1, questionText='Derivative?', updatedAt='2026-01-01T00:00:00Z')
    response = await client.post('/api/study/srs', json={'cards': [card]}, headers=headers)
    assert response.status == 200, await response.text()
    assert (await client.post('/api/study/srs', json={'cards': [{**card, 'questionText': 'stale', 'updatedAt': '2025-01-01T00:00:00Z'}]}, headers=headers)).status == 200
    cards = (await (await client.get('/api/study/srs', headers=headers)).json())['cards']
    assert cards[0]['questionText'] == 'Derivative?'
    assert (await (await client.get('/api/study/srs', headers=other)).json())['cards'] == []
    assert (await client.post('/api/study/srs', json={'cards': [{**card, 'id': 'bad'}]}, headers=headers)).status == 400
    assert (await client.post('/api/study/srs', json={'cards': [card] * 31}, headers=headers)).status == 400
    course_source = dict(courseId='course-toan-12-dao-ham', lessonId='dao-ham-kiem-tra', questionId='q1')
    course_card = {**card, 'id': 'course:course-toan-12-dao-ham:dao-ham-kiem-tra:q1', 'docId': 0, 'courseSource': course_source}
    assert (await client.post('/api/study/srs', json={'cards': [course_card]}, headers=headers)).status == 200
    assert (await client.post('/api/study/srs', json={'cards': [{**course_card, 'id': '1_q1'}]}, headers=headers)).status == 400
    await db.close()
    await db.connect()
    assert len((await (await client.get('/api/courses/progress', headers=headers)).json())['progress']) == 1
    assert len((await (await client.get('/api/study/exam_attempts', headers=headers)).json())['attempts']) == 1
    assert len((await (await client.get('/api/study/srs', headers=headers)).json())['cards']) == 2


@pytest.mark.asyncio
async def test_archive_restores_wal_snapshot_and_rejects_corruption(backend, tmp_path):
    _, db = backend
    await db.execute('CREATE TABLE restore_marker (value TEXT)')
    await db.execute("INSERT INTO restore_marker VALUES ('kept')")
    snapshot = tmp_path / 'snapshot.db'
    sha = snapshot_db(db.path, snapshot)
    archive = tmp_path / 'snapshot.zip'
    zip_snapshot(snapshot, archive)
    manifest = {'type': 'hyperhub.sqlite.v1', 'sha256': sha, 'single': True, 'filename': 'snapshot.zip'}
    class Attachment:
        def __init__(self, name, content): self.filename, self.content = name, content
        async def read(self): return self.content
        async def save(self, path):
            from pathlib import Path
            Path(path).write_bytes(self.content)
    zip_att = Attachment('snapshot.zip', archive.read_bytes())
    manifest_att = Attachment('snapshot.manifest.json', json.dumps(manifest).encode())
    msg = SimpleNamespace(author=SimpleNamespace(id=1), created_at=datetime.now(timezone.utc), attachments=[zip_att, manifest_att])
    async def history(**kwargs): yield msg
    channel = SimpleNamespace(id=2, name='database-test', guild=None, history=history)
    bot = SimpleNamespace(user=SimpleNamespace(id=1), get_channel=lambda _: channel)
    service = DatabaseBackupService()
    restored = tmp_path / 'restored.db'
    assert await service.restore_latest_archive_from_discord(bot, restored)
    with sqlite3.connect(restored) as conn:
        assert conn.execute('PRAGMA integrity_check').fetchone()[0] == 'ok'
        assert conn.execute('SELECT value FROM restore_marker').fetchone()[0] == 'kept'
    sentinel = restored.read_bytes()
    manifest_att.content = json.dumps({**manifest, 'sha256': '0' * 64}).encode()
    assert not await service.restore_latest_archive_from_discord(bot, restored)
    assert restored.read_bytes() == sentinel


@pytest.mark.asyncio
async def test_gateway_signature_contract(backend, monkeypatch):
    client, db = backend
    monkeypatch.setattr(settings, 'BOT_RPC_SECRET', 'test-only-local-signature-key')
    path = '/api/courses/progress'
    raw = json.dumps({'course_id': 'signed-course', 'lesson_id': 'signed-lesson'}).encode()
    timestamp = str(int(time.time()))
    signature = hmac.new(settings.BOT_RPC_SECRET.encode(), f'{timestamp}:POST:{path}:0:'.encode() + raw, hashlib.sha256).hexdigest()
    headers = {'Authorization': 'Bearer learner-one', 'Content-Type': 'application/json', 'X-Rpc-Timestamp': timestamp, 'X-Rpc-Signature': signature}
    assert (await client.post(path, data=raw, headers=headers)).status == 200
    assert (await client.post(path, data=raw + b' ', headers=headers)).status == 403
    assert (await client.post('/api/courses/enroll', data=raw, headers=headers)).status == 403
    assert len(await db.fetchall('SELECT * FROM course_progress_v2')) == 1
    assert await db.fetchall('SELECT * FROM course_enrollments') == []


@pytest.mark.asyncio
async def test_admin_actions_clear_stale_ban_schedule(backend):
    client, db = backend
    # Patch only the external admin identity/guild boundary, retaining actual HTTP middleware and SQL.
    bridge = next(route.handler.__self__ for route in client.app.router.routes() if getattr(route.handler, '__name__', '') == 'handle_admin_ban')
    bridge._verify_admin_access = AsyncMock(return_value={'id': '30', 'username': 'test admin'})
    repo = ModerationRepository(db)
    bridge.bot.moderation = repo
    guild = SimpleNamespace(id=10, ban=AsyncMock(), unban=AsyncMock())
    bridge.bot.get_guild.return_value = guild
    for endpoint in ('ban', 'unban'):
        await repo.schedule_unban(20, 'member', 10, 30, 'mod', 'test', '2026-01-01', '2026-01-02')
        response = await client.post(f'/api/admin/{endpoint}', json={'user_id': '20'}, headers={'Authorization': 'Bearer learner-one'})
        assert response.status == 200, await response.text()
        assert await repo.get_scheduled_unbans() == []
    guild.unban.side_effect = discord.NotFound(MagicMock(status=404, reason='Not Found'), 'Unknown Ban')
    await repo.schedule_unban(20, 'member', 10, 30, 'mod', 'test', '2026-01-01', '2026-01-02')
    response = await client.post('/api/admin/unban', json={'user_id': '20'}, headers={'Authorization': 'Bearer learner-one'})
    assert response.status == 200
    assert await repo.get_scheduled_unbans() == []
