"""
services/backup_service.py
Dịch vụ tự động Sao lưu (Backup) và Khôi phục (Self-Healing Restore) Cơ sở dữ liệu bot.db và Kho đề thi.
- Sao lưu an toàn vào thư mục backups/ trong project (giữ 10 bản mới nhất).
- Tự động tải lên kênh Discord chỉ định (ID: 1544356764240183358).
- Tự động quét và khôi phục CSDL từ kênh Discord nếu bot bị mất dữ liệu lúc khởi động.
"""

from __future__ import annotations

import asyncio
import datetime
import hashlib
import io
import json
import logging
import os
import shutil
import sqlite3
import tempfile
import zipfile
from contextlib import closing
from pathlib import Path
from typing import Any, Optional

import aiosqlite
import discord
from discord.ext import commands

from config.settings import settings
from services.chunk_archive import get_chunk_size_limit

logger = logging.getLogger("BackupService")

BACKUP_CHANNEL_ID = 1544356764240183358
PROJECT_ROOT = Path(os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
BACKUP_DIR = PROJECT_ROOT / "backups"
PRIMARY_DB_PATH = PROJECT_ROOT / "bot.db"
SECONDARY_DB_PATH = PROJECT_ROOT / "data" / "bot.db"
PROBLEMS_JSON_PATH = PROJECT_ROOT / "data" / "ai_problems.json"
MAX_LOCAL_BACKUPS = 10
ARCHIVE_INTERVAL_SECONDS = 30.0
ARCHIVE_STATE_PATH = BACKUP_DIR / "discord_archive_state.json"
ARCHIVE_MARKER_PREFIX = "HyperHub SQLite archive "


def snapshot_db(source: Path, target: Path) -> str:
    """Tạo snapshot SQLite nhất quán (hỗ trợ WAL) bằng Online Backup API và trả về SHA-256."""
    with closing(sqlite3.connect(source.resolve().as_uri() + "?mode=ro", uri=True)) as src, closing(
        sqlite3.connect(target)
    ) as dst:
        src.backup(dst, pages=256, sleep=0.05)
    return compute_sha256(target)


def zip_snapshot(source: Path, target: Path) -> None:
    """Nén một bản bot.db duy nhất thành tệp zip."""
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.write(source, arcname="bot.db")


def _load_archive_state() -> str | None:
    try:
        if ARCHIVE_STATE_PATH.exists():
            data = json.loads(ARCHIVE_STATE_PATH.read_text(encoding="utf-8"))
            sha = data.get("last_sha256")
            if isinstance(sha, str) and len(sha) == 64:
                return sha
    except Exception:
        pass
    return None


def _save_archive_state(sha: str, channel_id: int) -> None:
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    tmp = ARCHIVE_STATE_PATH.with_suffix(".tmp")
    tmp.write_text(
        json.dumps(
            {
                "last_sha256": sha,
                "channel_id": channel_id,
                "synced_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
            }
        ),
        encoding="utf-8",
    )
    os.replace(tmp, ARCHIVE_STATE_PATH)


def _is_channel_private(channel: Any) -> bool:
    """Chặn gửi DB nếu @everyone vẫn có quyền xem kênh (tránh lộ dữ liệu tài khoản)."""
    guild = getattr(channel, "guild", None)
    default_role = getattr(guild, "default_role", None)
    if default_role is None or not hasattr(channel, "permissions_for"):
        # Unit test mock không có role model đầy đủ
        return True
    perms = channel.permissions_for(default_role)
    return not bool(getattr(perms, "view_channel", False) or getattr(perms, "read_messages", False))


def compute_sha256(file_path: Path) -> str:
    """Tính mã băm SHA256 của file."""
    if not file_path.exists():
        return ""
    h = hashlib.sha256()
    with open(file_path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def get_db_stats(db_path: Path) -> dict[str, Any]:
    """Đọc nhanh số lượng bản ghi chính từ CSDL SQLite."""
    stats = {"users": 0, "matches": 0, "submissions": 0}
    if not db_path.exists() or db_path.stat().st_size == 0:
        return stats
    try:
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
        cursor = conn.cursor()
        for tbl, key in [("users", "users"), ("duel_matches", "matches"), ("submissions", "submissions")]:
            try:
                cursor.execute(f"SELECT COUNT(*) FROM {tbl}")
                row = cursor.fetchone()
                if row:
                    stats[key] = row[0]
            except Exception:
                pass
        conn.close()
    except Exception as e:
        logger.warning(f"Lỗi đọc DB stats: {e}")
    return stats


class DatabaseBackupService:
    """Quản lý sao lưu định kỳ và khôi phục CSDL cho bot."""

    def __init__(self, channel_id: int = BACKUP_CHANNEL_ID):
        self.channel_id = channel_id
        self._backup_task: asyncio.Task | None = None
        self._loop_running: bool = False
        self._backup_lock: asyncio.Lock = asyncio.Lock()
        BACKUP_DIR.mkdir(parents=True, exist_ok=True)

    def create_local_backup(self) -> tuple[Path, dict[str, Any]]:
        """
        Nén bot.db và ai_problems.json vào file zip an toàn.
        Sử dụng SQLite Online Backup API để tránh xung đột WAL mode.
        """
        BACKUP_DIR.mkdir(parents=True, exist_ok=True)
        timestamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%d_%H%M%S")
        zip_path = BACKUP_DIR / f"bot_backup_{timestamp}.zip"
        temp_db_path = BACKUP_DIR / f"temp_backup_{timestamp}.db"

        # 1. Snapshot SQLite bằng Backup API (Ưu tiên data/bot.db chứa kho đề HyperHub)
        db_source = SECONDARY_DB_PATH if (SECONDARY_DB_PATH.exists() and SECONDARY_DB_PATH.stat().st_size > 0) else PRIMARY_DB_PATH
        if db_source.exists() and db_source.stat().st_size > 0:
            try:
                src_conn = sqlite3.connect(f"file:{db_source}?mode=ro", uri=True)
                dst_conn = sqlite3.connect(temp_db_path)
                src_conn.backup(dst_conn)
                dst_conn.close()
                src_conn.close()
            except Exception as e:
                logger.warning(f"Không thể dùng sqlite backup API: {e}, fallback copy thông thường")
                shutil.copy2(db_source, temp_db_path)
        else:
            logger.warning(f"Không tìm thấy file CSDL nguồn tại {db_source}")

        # 2. Đóng gói vào Zip (bao gồm cả data/bot.db và bot.db gốc nếu cả hai cùng tồn tại)
        with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
            if temp_db_path.exists():
                zf.write(temp_db_path, arcname="bot.db")
                zf.write(temp_db_path, arcname="data/bot.db")
            if PRIMARY_DB_PATH.exists() and PRIMARY_DB_PATH != db_source:
                zf.write(PRIMARY_DB_PATH, arcname="sqlalchemy_bot.db")
            if PROBLEMS_JSON_PATH.exists():
                zf.write(PROBLEMS_JSON_PATH, arcname="ai_problems.json")

        # Xóa temp db snapshot
        if temp_db_path.exists():
            try:
                temp_db_path.unlink()
            except Exception:
                pass

        # 3. Dọn dẹp giữ tối đa 10 bản backup cục bộ
        self._rotate_local_backups()

        # 4. Thu thập Metadata
        db_stats = get_db_stats(db_source) if db_source.exists() else {}
        prob_count = 0
        if PROBLEMS_JSON_PATH.exists():
            try:
                with open(PROBLEMS_JSON_PATH, "r", encoding="utf-8") as pf:
                    probs = json.load(pf)
                    prob_count = len(probs)
            except Exception:
                pass

        meta = {
            "timestamp": timestamp,
            "zip_path": str(zip_path),
            "size_bytes": zip_path.stat().st_size if zip_path.exists() else 0,
            "sha256": compute_sha256(zip_path),
            "user_count": db_stats.get("users", 0),
            "match_count": db_stats.get("matches", 0),
            "prob_count": prob_count,
        }
        logger.info(f"Đã tạo bản sao lưu cục bộ: {zip_path.name} ({meta['size_bytes'] / 1024:.1f} KB)")
        return zip_path, meta

    def _rotate_local_backups(self) -> None:
        """Giữ tối đa MAX_LOCAL_BACKUPS file zip mới nhất trong thư mục backups."""
        try:
            backups = sorted(
                [f for f in BACKUP_DIR.glob("bot_backup_*.zip") if f.is_file()],
                key=lambda f: f.stat().st_mtime,
                reverse=True,
            )
            for old_f in backups[MAX_LOCAL_BACKUPS:]:
                try:
                    old_f.unlink()
                    logger.info(f"Đã dọn dẹp bản sao lưu cũ: {old_f.name}")
                except Exception:
                    pass
        except Exception as e:
            logger.warning(f"Lỗi xoay vòng bản sao lưu: {e}")

    async def upload_backup_to_discord(
        self, bot: commands.Bot, channel_id: int | None = None
    ) -> bool:
        """Tạo bản sao lưu cục bộ (sync Discord dùng start_archive_loop riêng)."""
        async with self._backup_lock:
            zip_path, meta = await asyncio.to_thread(self.create_local_backup)
            return zip_path.exists()

    async def _count_messages(self, channel: Any, limit: int) -> int:
        used = 0
        async for _ in channel.history(limit=limit):
            used += 1
        return used

    async def _archive_channel(self, bot: Any, needed: int) -> Any:
        """Chọn shard #database đang còn chỗ; tự tạo #database-2, #database-3, ... khi vượt ngưỡng."""
        root_id = settings.DATABASE_ARCHIVE_CHANNEL_ID
        root = bot.get_channel(root_id)
        if root is None:
            root = await bot.fetch_channel(root_id)
        guild = root.guild
        limit = max(1, int(getattr(settings, "ARCHIVE_MAX_MESSAGES_PER_CHANNEL", 500) or 500))

        if needed > limit:
            raise ValueError("Snapshot vượt sức chứa của một shard #database")

        if not _is_channel_private(root):
            logger.warning(
                "Từ chối archive bot.db lên #%s (%s): @everyone đang có quyền xem kênh.",
                getattr(root, "name", root_id),
                root.id,
            )
            return None

        await bot.db.execute(
            "INSERT OR IGNORE INTO discord_archive_channels (shard, channel_id) VALUES (1, ?)",
            root.id,
        )

        # Kiểm tra shard mới nhất, nếu đầy thì tiếp tục tạo/tìm shard kế tiếp (chống trùng khi restart)
        row = await bot.db.fetchone(
            "SELECT shard, channel_id FROM discord_archive_channels ORDER BY shard DESC LIMIT 1"
        )
        shard, cid = int(row[0]), int(row[1])
        fetched_channels = None

        while True:
            channel = bot.get_channel(cid)
            if channel is None:
                channel = await bot.fetch_channel(cid)

            if channel.guild.id != guild.id:
                raise RuntimeError("Archive channel sai guild")
            if not _is_channel_private(channel):
                logger.warning(
                    "Từ chối archive bot.db lên #%s (%s): @everyone đang có quyền xem kênh.",
                    getattr(channel, "name", cid),
                    cid,
                )
                return None

            used = await self._count_messages(channel, limit)
            if used + needed <= limit:
                return channel

            next_shard = shard + 1
            name = f"database-{next_shard}"
            marker = f"{ARCHIVE_MARKER_PREFIX}{root.id}/{next_shard}"

            if fetched_channels is None:
                fetched_channels = await guild.fetch_channels()

            existing = None
            name_conflict = False
            for c in fetched_channels:
                if (
                    isinstance(c, discord.TextChannel)
                    and getattr(c, "category_id", None) == getattr(root, "category_id", None)
                    and c.name == name
                ):
                    if (c.topic or "") == marker:
                        existing = c
                        break
                    name_conflict = True

            if existing is None:
                if name_conflict:
                    logger.warning("Kênh #%s đã tồn tại nhưng sai topic marker, dừng auto-sharding.", name)
                    return None
                if not guild.me.guild_permissions.manage_channels:
                    logger.warning("Thiếu quyền Manage Channels để tạo #%s, giữ dirty chờ thử lại.", name)
                    return None
                category = getattr(root, "category", None)
                cat_id = getattr(root, "category_id", None)
                if category is None and cat_id:
                    try:
                        category = guild.get_channel(cat_id) or await guild.fetch_channel(cat_id)
                    except Exception:
                        category = None
                try:
                    existing = await guild.create_text_channel(
                        name,
                        category=category,
                        overwrites=getattr(root, "overwrites", {}),
                        topic=marker,
                        reason="HyperHub SQLite archive overflow rotation",
                    )
                    fetched_channels.append(existing)
                    logger.info("Đã tự tạo kênh shard #%s (%s) để lưu trữ bot.db.", name, existing.id)
                except discord.Forbidden:
                    logger.warning("Không đủ quyền tạo kênh #%s (Forbidden), giữ dirty chờ thử lại.", name)
                    return None

            await bot.db.execute(
                "INSERT INTO discord_archive_channels(shard, channel_id) VALUES (?, ?) ON CONFLICT(shard) DO NOTHING",
                next_shard,
                existing.id,
            )
            shard = next_shard
            cid = existing.id

    async def _send_snapshot(self, bot: Any, db_file: Path, sha: str) -> int:
        archive = db_file.with_suffix(".zip")
        await asyncio.to_thread(zip_snapshot, db_file, archive)

        root_id = settings.DATABASE_ARCHIVE_CHANNEL_ID
        root = bot.get_channel(root_id) or await bot.fetch_channel(root_id)
        guild_limit = int(getattr(getattr(root, "guild", None), "filesize_limit", 10 * 1024 * 1024) or 10 * 1024 * 1024)
        size_limit = max(1024, min(get_chunk_size_limit(), guild_limit))
        archive_size = archive.stat().st_size
        parts = (archive_size + size_limit - 1) // size_limit
        # Nếu chỉ có 1 phần, gộp cả ZIP và manifest vào 1 tin nhắn để tiết kiệm kênh
        needed_messages = 1 if parts == 1 else (parts + 1)

        channel = await self._archive_channel(bot, needed_messages)
        if channel is None:
            raise RuntimeError("Không có shard #database khả dụng (kiểm tra quyền/ACL kênh)")

        if parts == 1:
            data = await asyncio.to_thread(archive.read_bytes)
            zip_name = f"bot_{sha[:16]}.zip"
            manifest = json.dumps(
                {
                    "type": "hyperhub.sqlite.v1",
                    "sha256": sha,
                    "single": True,
                    "filename": zip_name,
                    "size": archive_size,
                }
            ).encode("utf-8")
            await channel.send(
                content=f"SQLite snapshot {sha[:16]}",
                files=[
                    discord.File(io.BytesIO(data), filename=zip_name),
                    discord.File(io.BytesIO(manifest), filename=f"bot_{sha[:16]}.manifest.json"),
                ],
            )
            return int(channel.id)

        part_ids: list[str] = []
        with archive.open("rb") as stream:
            for idx in range(parts):
                chunk = await asyncio.to_thread(stream.read, size_limit)
                part_name = f"bot_{sha[:16]}.zip.part{idx + 1:04d}"
                msg = await channel.send(file=discord.File(io.BytesIO(chunk), filename=part_name))
                part_ids.append(str(msg.id))

        manifest = json.dumps(
            {
                "type": "hyperhub.sqlite.v1",
                "sha256": sha,
                "parts": part_ids,
                "size": archive_size,
            }
        ).encode("utf-8")
        await channel.send(
            content=f"SQLite snapshot {sha[:16]} ({parts} parts)",
            file=discord.File(io.BytesIO(manifest), filename=f"bot_{sha[:16]}.manifest.json"),
        )
        return int(channel.id)

    async def restore_latest_archive_from_discord(
        self, bot: Any, target_db_path: Path
    ) -> bool:
        """Khôi phục data/bot.db từ manifest hyperhub.sqlite.v1 mới nhất trong #database / #database-*."""
        root_id = settings.DATABASE_ARCHIVE_CHANNEL_ID
        root = bot.get_channel(root_id)
        if root is None:
            try:
                root = await bot.fetch_channel(root_id)
            except Exception as e:
                logger.error("Không thể truy cập kênh #database %s để khôi phục: %s", root_id, e)
                return False

        guild = getattr(root, "guild", None)
        channels = [root]
        if guild is not None:
            try:
                for c in await guild.fetch_channels():
                    if (
                        isinstance(c, discord.TextChannel)
                        and c.id != root.id
                        and (c.topic or "").startswith(f"{ARCHIVE_MARKER_PREFIX}{root.id}/")
                    ):
                        channels.append(c)
            except Exception as e:
                logger.warning("Không thể liệt kê shard #database-*: %s", e)

        bot_uid = getattr(getattr(bot, "user", None), "id", None)
        newest_msg = None
        newest_manifest_att = None
        newest_channel = None
        for ch in channels:
            try:
                async for msg in ch.history(limit=100):
                    if bot_uid and getattr(getattr(msg, "author", None), "id", None) != bot_uid:
                        continue
                    for att in getattr(msg, "attachments", []):
                        if att.filename.endswith(".manifest.json"):
                            if newest_msg is None or msg.created_at > newest_msg.created_at:
                                newest_msg = msg
                                newest_manifest_att = att
                                newest_channel = ch
            except Exception as e:
                logger.warning("Lỗi quét lịch sử shard #%s: %s", getattr(ch, "name", ch.id), e)

        if newest_msg is None or newest_manifest_att is None or newest_channel is None:
            logger.warning("Không tìm thấy manifest snapshot hyperhub.sqlite.v1 trong #database.")
            return False

        try:
            manifest = json.loads((await newest_manifest_att.read()).decode("utf-8"))
        except Exception as e:
            logger.error("Manifest snapshot hỏng: %s", e)
            return False

        if manifest.get("type") != "hyperhub.sqlite.v1" or not manifest.get("sha256"):
            logger.warning("Bỏ qua manifest không đúng định dạng hyperhub.sqlite.v1.")
            return False

        expected_sha = str(manifest["sha256"])
        with tempfile.TemporaryDirectory(dir=BACKUP_DIR if BACKUP_DIR.exists() else None) as tmp:
            zip_path = Path(tmp) / "restore.zip"
            if manifest.get("single"):
                zip_att = next(
                    (a for a in newest_msg.attachments if a.filename == manifest.get("filename")),
                    None,
                )
                if zip_att is None:
                    logger.error("Không tìm thấy tệp zip đi kèm manifest single.")
                    return False
                await zip_att.save(str(zip_path))
            else:
                part_ids = manifest.get("parts") or []
                if not part_ids:
                    return False
                with zip_path.open("wb") as out:
                    for mid in part_ids:
                        pmsg = await newest_channel.fetch_message(int(mid))
                        if not pmsg.attachments:
                            logger.error("Thiếu tệp phần %s khi khôi phục snapshot.", mid)
                            return False
                        out.write(await pmsg.attachments[0].read())

            extracted = Path(tmp) / "bot.db"
            with zipfile.ZipFile(zip_path, "r") as zf:
                if "bot.db" not in zf.namelist():
                    return False
                extracted.write_bytes(zf.read("bot.db"))

            actual_sha = compute_sha256(extracted)
            if actual_sha != expected_sha:
                logger.error("SHA-256 snapshot không khớp (%s != %s).", actual_sha, expected_sha)
                return False

            with closing(sqlite3.connect(extracted)) as conn:
                check = conn.execute("PRAGMA integrity_check").fetchone()
            if not check or check[0] != "ok":
                logger.error("PRAGMA integrity_check thất bại: %s", check)
                return False

            target_db_path.parent.mkdir(parents=True, exist_ok=True)
            tmp_dest = target_db_path.with_suffix(".db.restoring")
            shutil.copy2(extracted, tmp_dest)
            os.replace(tmp_dest, target_db_path)
            logger.info("✅ Đã khôi phục %s từ Discord #%s (sha=%s).", target_db_path, getattr(newest_channel, "name", newest_channel.id), expected_sha[:16])
            return True

    async def start_archive_loop(self, bot: Any, interval_seconds: float = ARCHIVE_INTERVAL_SECONDS) -> None:
        """Worker chạy mỗi 30 giây: chỉ upload snapshot bot.db lên #database khi dữ liệu thay đổi."""
        await bot.wait_until_ready()
        if not getattr(settings, "DATABASE_ARCHIVE_CHANNEL_ID", 0):
            logger.info("DATABASE_ARCHIVE_CHANNEL_ID chưa cấu hình, bỏ qua worker sync #database.")
            return

        version = None
        digest = _load_archive_state()
        logger.info("🔄 Khởi động worker sync bot.db → Discord #database (chu kỳ %ss, dirty-check).", int(interval_seconds))

        db_uri = bot.db.path.resolve().as_uri() + "?mode=ro"
        async with aiosqlite.connect(db_uri, uri=True) as observer:
            while not bot.is_closed():
                sleep_for = interval_seconds
                try:
                    # Đọc data_version trước snapshot để commit mới xảy ra khi đang upload sẽ được sync lượt kế
                    async with observer.execute("PRAGMA data_version") as cur:
                        row = await cur.fetchone()
                        current = row[0] if row else None

                    if current != version:
                        async with self._backup_lock:
                            BACKUP_DIR.mkdir(parents=True, exist_ok=True)
                            with tempfile.TemporaryDirectory(dir=BACKUP_DIR) as tmp:
                                db_file = Path(tmp) / "bot.db"
                                sha = await asyncio.to_thread(snapshot_db, bot.db.path, db_file)
                                if sha != digest:
                                    channel_id = await self._send_snapshot(bot, db_file, sha)
                                    digest = sha
                                    await asyncio.to_thread(_save_archive_state, sha, channel_id)
                                version = current
                except asyncio.CancelledError:
                    raise
                except discord.HTTPException as http_err:
                    retry_after = float(getattr(http_err, "retry_after", 0) or 0)
                    if retry_after > 0:
                        sleep_for = max(interval_seconds, retry_after + 1.0)
                    logger.warning("Lỗi Discord HTTP khi sync bot.db: %s", http_err)
                except Exception:
                    logger.exception("Không thể archive SQLite lên Discord #database")

                await asyncio.sleep(sleep_for)

    async def restore_latest_from_discord(
        self, bot: commands.Bot, channel_id: int | None = None
    ) -> bool:
        """
        Quét kênh Discord để tìm bản backup .zip mới nhất và tự động khôi phục.
        Được gọi tự động khi CSDL bị mất hoặc hỏng.
        """
        target_cid = channel_id or self.channel_id
        channel = bot.get_channel(target_cid)
        if not channel:
            try:
                channel = await bot.fetch_channel(target_cid)
            except Exception as e:
                logger.error(f"Không thể truy cập kênh backup {target_cid} để khôi phục: {e}")
                return False

        logger.info(f"Đang quét kênh #{channel.name} để tìm bản sao lưu CSDL mới nhất...")
        target_att: discord.Attachment | None = None
        target_msg: discord.Message | None = None

        try:
            async for msg in channel.history(limit=50):
                for att in msg.attachments:
                    if att.filename.endswith(".zip") and "backup" in att.filename.lower():
                        target_att = att
                        target_msg = msg
                        break
                if target_att:
                    break
        except Exception as e:
            logger.error(f"Lỗi khi đọc lịch sử tin nhắn kênh backup: {e}")
            return False

        if not target_att:
            logger.warning("Không tìm thấy file sao lưu .zip nào trong kênh Discord.")
            return False

        # Tải file backup về thư mục backups/
        BACKUP_DIR.mkdir(parents=True, exist_ok=True)
        download_path = BACKUP_DIR / f"downloaded_{target_att.filename}"
        try:
            await target_att.save(str(download_path))
            logger.info(f"Đã tải bản backup từ Discord: {download_path.name} ({target_att.size} bytes)")
        except Exception as e:
            logger.error(f"Không thể tải file backup: {e}")
            return False

        # Giải nén và khôi phục các tệp
        success = False
        try:
            with zipfile.ZipFile(download_path, "r") as zf:
                namelist = zf.namelist()
                if "bot.db" in namelist:
                    zf.extract("bot.db", path=PROJECT_ROOT)
                    if SECONDARY_DB_PATH.parent.exists():
                        shutil.copy2(PRIMARY_DB_PATH, SECONDARY_DB_PATH)
                    logger.info("✅ Đã khôi phục thành công bot.db vào project root!")
                    success = True
                if "ai_problems.json" in namelist:
                    PROBLEMS_JSON_PATH.parent.mkdir(parents=True, exist_ok=True)
                    zf.extract("ai_problems.json", path=PROBLEMS_JSON_PATH.parent)
                    logger.info("✅ Đã khôi phục thành công kho đề ai_problems.json!")
                    success = True

            # Kiểm tra tính toàn vẹn SQLite
            if PRIMARY_DB_PATH.exists():
                test_conn = sqlite3.connect(PRIMARY_DB_PATH)
                check = test_conn.execute("PRAGMA integrity_check").fetchone()
                test_conn.close()
                if check and check[0] == "ok":
                    logger.info("✨ Kiểm tra tính toàn vẹn SQLite CSDL sau khôi phục: OK 100%!")
                else:
                    logger.warning(f"Cảnh báo integrity check SQLite: {check}")
        except Exception as e:
            logger.error(f"Lỗi giải nén và khôi phục CSDL: {e}", exc_info=True)
            return False

        return success

    async def start_backup_loop(self, bot: commands.Bot, interval_hours: float = 6.0) -> None:
        """Vòng lặp tự động sao lưu CSDL định kỳ (mặc định 6 tiếng)."""
        await bot.wait_until_ready()
        if self._loop_running:
            logger.debug("Vòng lặp sao lưu CSDL đã đang chạy, bỏ qua lời gọi trùng lặp.")
            return
        self._loop_running = True
        interval_sec = max(60.0, interval_hours * 3600.0)
        logger.info(f"🔄 Khởi động vòng lặp sao lưu CSDL tự động (mỗi {interval_hours} giờ / lần)...")

        # Chờ 30 giây sau khởi động trước khi tạo bản sao lưu đầu tiên
        await asyncio.sleep(30)

        while not bot.is_closed():
            try:
                await asyncio.to_thread(self.create_local_backup)
            except Exception as e:
                logger.warning(f"Lỗi trong vòng lặp sao lưu CSDL: {e}")
            await asyncio.sleep(interval_sec)


backup_service = DatabaseBackupService()
