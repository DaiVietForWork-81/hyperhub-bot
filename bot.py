"""Điểm khởi chạy chính và quản lý vòng đời Discord Competitive Programming Bot (100% Tiếng Việt)."""

import os
import sys
from pathlib import Path

# Xác định thư mục Bot và chuyển working directory sang Bot
ROOT_DIR = Path(__file__).parent.resolve()
BOT_DIR = ROOT_DIR / "Bot" if (ROOT_DIR / "Bot").exists() else ROOT_DIR
os.chdir(BOT_DIR)
if str(BOT_DIR) not in sys.path:
    sys.path.insert(0, str(BOT_DIR))
PROJECT_ROOT = BOT_DIR.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

# Tối ưu hóa CPU cho môi trường máy chủ / container giới hạn CPU (<= 0.35 core)
# Giới hạn tất cả các thư viện C/C++/BLAS/OpenMP/Rayon chỉ dùng tối đa 1 thread
# để tránh cạnh tranh context switch và bị cgroups bóp nghẹt CPU quota.
os.environ.setdefault("OMP_NUM_THREADS", "1")
os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
os.environ.setdefault("MKL_NUM_THREADS", "1")
os.environ.setdefault("VECLIB_MAXIMUM_THREADS", "1")
os.environ.setdefault("NUMEXPR_NUM_THREADS", "1")
os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")
os.environ.setdefault("RAYON_NUM_THREADS", "1")

# Giảm tần suất dọn rác (GC) toàn cục để tiết kiệm chu kỳ CPU khi nhàn rỗi
import gc
try:
    gc.set_threshold(50000, 10, 10)
except Exception:
    pass

# Chế độ headless (pythonw.exe / service ẩn): sys.stdout / sys.stderr là None
# Cần gán os.devnull ngay từ đầu để các lệnh print() trong run_preflight_checks() không gây crash
if sys.stdout is None:
    try:
        sys.stdout = open(os.devnull, "w", encoding="utf-8")
    except Exception:
        pass
if sys.stderr is None:
    try:
        sys.stderr = open(os.devnull, "w", encoding="utf-8")
    except Exception:
        pass

# Đảm bảo UTF-8 an toàn cho console trên Windows
if sys.platform == "win32":
    try:
        if sys.stdout is not None and hasattr(sys.stdout, "reconfigure"):
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        if sys.stderr is not None and hasattr(sys.stderr, "reconfigure"):
            sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

# Kiểm tra & tự động chuẩn bị môi trường: pip packages, C++ engine, Node.js, .env
from utils.bootstrap import run_preflight_checks
run_preflight_checks()

import asyncio
import discord
from discord.ext import commands


from config.settings import settings
from pathlib import Path
from database.database import Database, close_db_engine, init_db
from database.cooldown import CooldownRepository
from database.moderation import ModerationRepository
from database.config import ConfigRepository
from services.ban_scheduler import BanScheduler
from utils import embeds
# [ARCHIVED] Ranked 1:1 Duel Worker — đã lưu trữ tại archived/duel_arena/
# from services.ai_worker import (
#     start_ollama_daemon,
#     stop_ollama_daemon,
#     problem_worker,
# )
from utils.embeds import error_embed
from utils.logger import setup_logger

# Khởi tạo bộ ghi log chuẩn có màu và xoay vòng file
logger = setup_logger(log_level=settings.LOG_LEVEL)

INITIAL_EXTENSIONS = [
    # [NOT FINISHED] Phân hệ Tạo Đề Thi AI — Lưu tại not_finished/exam_generator/ để sử dụng trong tương lai
    # "not_finished.exam_generator.cogs.check_token",
    # "not_finished.exam_generator.cogs.exam_generator_cog",
    # "not_finished.exam_generator.cogs.info_board_cog",
    "cogs.help",
    "cogs.admin",
    "cogs.server_defense",
    "cogs.doc_intake",          # Kênh nộp tài liệu — nhận file/link & phân loại
    "cogs.doc_search",          # Kênh tra cứu đề thi — tra cứu chi tiết & mô tả
    "cogs.link_scanner",        # Quét link an toàn
    "cogs.moderation",          # Lệnh kiểm duyệt
    "cogs.warnings",            # Hệ thống cảnh báo
    "cogs.rolemanager",         # Quản lý role
    "cogs.conflict_moderator",  # Giám sát xung đột AI
    "cogs.lists",               # Danh sách lệnh
    # "cogs.exam_generator_cog",  # Tạo đề thi AI (Đã ngừng sử dụng)
    "cogs.info_board_cog",      # Bảng thông tin & Role Info
    "cogs.web_verify_cog",      # 🔐 Kênh #verify (Cấp mã xác minh đăng nhập Web 5 phút)
    "cogs.study_practice_cog",  # 🎯 Tính năng Học Tập & Luyện Đề
    # === HYPERHUB (ORBIT | TIN HỌC) — ĐẤU TRƯỜNG THI ĐẤU TIN HỌC (CP ARENA & DUEL 1:1) ===
    "cogs.codeforces",          # Liên kết tài khoản Codeforces tự động (#✅・accounts)
    "cogs.mode_selector",       # Sổ tay 6 Embeds & Chọn chế độ Freedom / Ranked 1:1 (#📤・mode)
    "cogs.contest",             # Danh mục cuộc thi Codeforces & Bài tập theo Div/Tier (#📋・contest)
    "cogs.submission",          # Trạm nộp bài trực tiếp Sandbox 17 ngôn ngữ (#📤・submit)
    "cogs.ranked_duel",         # Đấu trường đối kháng Ranked 1:1 thời gian thực (#📋・ranked)
    "cogs.leaderboard",         # Bảng xếp hạng Top 50 Freedom & Ranked 1:1 (#✅・leaderboard)
    "cogs.search",              # Tra cứu đề bài, thuật toán (Editorial) & Code mẫu (/search)
    "cogs.profile",             # Hồ sơ thi đấu Competitive Programming (/profile)
]


# Danh sách slash commands được phép tồn tại trên server (mọi lệnh khác bị gỡ khỏi tree).
# Cogs (panels, buttons, listeners) vẫn chạy bình thường — chỉ cắt mặt lệnh slash.
COMMAND_ALLOWLIST = {
    "reload", "status",
    "kick", "ban", "unban", "mute", "unmute", "reset",
    "warn", "deletewarn", "warntest",
    "backup_server", "restore_server", "lockdown",
    "timde", "layde", "timtailieu", "dongbokhode", "gothailieu",
    "luyende",
    # Lệnh Thi Đấu Tin Học (HyperHub CP Arena & Ranked Duel 1:1)
    "profile", "search", "view", "setup_mode",
}


def prune_tree_commands(bot) -> int:
    """Gỡ mọi slash command/group khỏi tree nếu không nằm trong COMMAND_ALLOWLIST.
    Trả về số lệnh còn lại. Chạy sau load/reload cogs, trước tree.sync()."""
    try:
        from discord import app_commands
        removed = 0
        for cmd in list(bot.tree.get_commands()):
            if isinstance(cmd, app_commands.Group):
                bot.tree.remove_command(cmd.name)
                removed += 1
            elif cmd.name not in COMMAND_ALLOWLIST:
                bot.tree.remove_command(cmd.name)
                removed += 1
        kept = len(bot.tree.get_commands())
        logger.info(f"[prune] Đã gỡ {removed} lệnh ngoài allowlist, giữ lại {kept} lệnh.")
        return kept
    except Exception as e:
        logger.warning(f"[prune] Lỗi khi cắt slash commands: {e}")
        return 0


class CompetitiveProgrammingBot(commands.Bot):
    """Lớp Bot Discord điều phối hệ thống Orbit | Vietnam (kho đề + web)."""

    def __init__(self):
        intents = discord.Intents.default()
        intents.members = True  # Bắt buộc để kiểm tra thành viên server & phân quyền
        intents.message_content = (
            True  # Bắt buộc để nhận diện nội dung tin nhắn và lệnh
        )

        super().__init__(
            command_prefix="!",
            intents=intents,
            help_command=None,
            chunk_guilds_at_startup=False,  # CỰC KỲ QUAN TRỌNG: Không tải toàn bộ members lúc bật bot để tránh spike CPU 100%
        )

        # Orbit Services & Database initialization
        self.settings = settings
        self.db = Database(Path(__file__).resolve().parent / "data" / "bot.db")
        self.cooldowns = CooldownRepository(self.db)
        self.moderation = ModerationRepository(self.db)
        self.config = ConfigRepository(self.db)
        self.scheduler = BanScheduler(self, self.moderation)
        self._cleanup_task: asyncio.Task | None = None
        self._archive_task: asyncio.Task | None = None
        self._ready_initialized: bool = False
        self._channels_setup_done: bool = False

    async def setup_hook(self) -> None:
        """Thực thi trong quá trình khởi động bot trước khi kết nối Gateway Discord."""
        # Giới hạn ThreadPoolExecutor của asyncio.to_thread tối đa 2 workers để không ngốn CPU trên server 0.35 core
        import concurrent.futures
        self.loop.set_default_executor(
            concurrent.futures.ThreadPoolExecutor(max_workers=2, thread_name_prefix="OrbitWorker")
        )

        # Kiểm tra data/bot.db có tồn tại hay không; chỉ khôi phục khi thiếu/rỗng (không ghi đè DB hợp lệ)
        try:
            from services.backup_service import backup_service
            if not self.db.path.exists() or self.db.path.stat().st_size == 0:
                logger.warning("⚠️ Không tìm thấy data/bot.db hoặc CSDL rỗng! Đang khôi phục từ Discord #database...")
                restored = await backup_service.restore_latest_archive_from_discord(self, self.db.path)
                if restored:
                    logger.info("✨ [Self-Healing] Đã tự động khôi phục data/bot.db từ Discord #database!")
        except Exception as re:
            logger.warning(f"[Self-Healing] Không thể tự động khôi phục data/bot.db từ Discord: {re}")

        logger.info("Đang khởi tạo cấu trúc bảng cơ sở dữ liệu...")
        await init_db()
        try:
            await self.db.connect()

            # === BẢO VỆ MÁY CHỦ RAM THẤP (LOW-RAM AUTO-GUARD) ===
            total_ram_mb = 0
            try:
                import psutil
                total_ram_mb = int(psutil.virtual_memory().total // (1024 * 1024))
            except Exception:
                try:
                    # Linux /proc/meminfo fallback
                    with open("/proc/meminfo", "r") as f:
                        for line in f:
                            if line.startswith("MemTotal:"):
                                total_ram_mb = int(line.split()[1]) // 1024
                                break
                except Exception:
                    pass

            embedding_cfg = bool(getattr(settings, "EMBEDDING_ENABLED", False))
            if total_ram_mb > 0 and total_ram_mb < 1200:
                if embedding_cfg:
                    logger.warning(
                        f"🛡️ [Low-RAM Auto-Guard] Phát hiện máy chủ RAM thấp ({total_ram_mb}MB < 1200MB). "
                        "Tự động tắt hoàn toàn model AI ONNX để tránh crash OOM (Out Of Memory), chuyển sang SQLite FTS5 + C++ Native Core."
                    )
                embedding_cfg = False
                if getattr(settings, "OLLAMA_ENABLED", True):
                    logger.warning(
                        f"🛡️ [Low-RAM Auto-Guard] Phát hiện máy chủ RAM thấp ({total_ram_mb}MB < 1200MB). "
                        "Tự động tắt OLLAMA_ENABLED=False để bảo vệ VPS 512MB RAM."
                    )
                    settings.OLLAMA_ENABLED = False


            if embedding_cfg:
                from services.embedding_service import DocumentEmbeddingService
                self.embedding_service = DocumentEmbeddingService.get_instance(self.db)
                self.embedding_service.start_background_sync()
            else:
                self.embedding_service = None
                logger.info(
                    "Chế độ Tiết Kiệm RAM / Zero-AI: EMBEDDING_ENABLED=false — Không nạp model ONNX (~350MB+), "
                    "hệ thống đọc và tra cứu tài liệu dùng 100% SQLite FTS5 (unicode61) + C++ Native Core."
                )

            theme_color = await self.config.get_embed_color()
            if theme_color is not None:
                embeds.set_theme_color(theme_color)
            if getattr(settings, "LOGO_URL", ""):
                embeds.set_logo_url(settings.LOGO_URL)
        except Exception as e:
            logger.warning(f"Lỗi khởi tạo Orbit Database: {e}")

        logger.info("Đang nạp các module Cogs...")
        for ext in INITIAL_EXTENSIONS:
            try:
                await self.load_extension(ext)
                logger.info(f"Đã nạp thành công module: {ext}")
            except Exception as e:
                logger.warning(f"⚠️ Phát hiện lỗi khi nạp module {ext}: {e}. Đang kích hoạt AI Local Self-Healing...")
                try:
                    from services.self_healer import SelfHealer
                    healed = await SelfHealer.try_heal_extension(ext, e)
                    if healed:
                        await self.load_extension(ext)
                        logger.info(f"✨ [Self-Healing] AI Local đã tự động sửa lỗi và nạp thành công module {ext}!")
                        continue
                except Exception as heal_e:
                    logger.warning(f"[Self-Healing] Không thể tự động vá lỗi cho {ext}: {heal_e}")
                logger.error(f"Lỗi khi nạp module {ext}: {e}", exc_info=True)

        # [ARCHIVED] Ranked Duel Worker — đã lưu trữ tại archived/duel_arena/
        # self.loop.create_task(asyncio.to_thread(start_ollama_daemon))

        # Cắt slash commands ngoài allowlist + gỡ toàn bộ prefix commands (!...)
        prune_tree_commands(self)
        for cmd in list(self.commands):
            try:
                self.remove_command(cmd.name)
            except Exception:
                pass
        logger.info("Đã vô hiệu hóa toàn bộ prefix commands (chỉ dùng slash trong allowlist).")

        # Đồng bộ Slash Commands thông minh: chỉ gọi API Discord khi có lệnh mới/thay đổi
        import hashlib
        try:
            cmd_sigs = sorted([f"{cmd.name}:{cmd.description}" for cmd in self.tree.get_commands()])
            current_hash = hashlib.md5("".join(cmd_sigs).encode("utf-8")).hexdigest()
            hash_file = Path("data/.tree_sync.hash")
            last_hash = hash_file.read_text("utf-8").strip() if hash_file.exists() else ""

            if current_hash == last_hash:
                logger.info(
                    f"⚡ Slash Commands ({len(cmd_sigs)} lệnh) đã được đồng bộ trước đó, bỏ qua REST API sync để tăng tốc khởi động."
                )
            else:
                logger.info(
                    f"Đang đồng bộ {len(cmd_sigs)} lệnh Slash Commands với Discord REST API..."
                )
                synced = await self.tree.sync()
                hash_file.parent.mkdir(parents=True, exist_ok=True)
                hash_file.write_text(current_hash, encoding="utf-8")
                logger.info(f"✅ Đã đồng bộ thành công {len(synced)} lệnh Slash Commands.")
        except Exception as e:
            logger.warning(f"Lỗi khi kiểm tra/đồng bộ Slash Commands: {e}")

        from cogs.doc_intake import DocumentIntakeControlView
        from cogs.link_scanner import LinkScannerControlView
        from cogs.info_board_cog import InfoBoardRefreshView
        from cogs.web_verify_cog import WebVerifyControlView
        from services.system_sync_service import SystemControlView, SystemUpdateView

        self.add_view(DocumentIntakeControlView())
        self.add_view(LinkScannerControlView())
        self.add_view(InfoBoardRefreshView())
        self.add_view(WebVerifyControlView())
        self.add_view(SystemControlView())
        self.add_view(SystemUpdateView())

        # Persistent Views cho Đấu Trường Thi Đấu Tin Học (HyperHub CP Arena)
        try:
            from cogs.codeforces import CFChannelControlView
            from cogs.mode_selector import ModeInteractiveView
            from cogs.submission import SubmitChannelControlView
            from cogs.leaderboard import RankChannelLeaderboardView

            self.add_view(CFChannelControlView())
            self.add_view(ModeInteractiveView(self))
            self.add_view(SubmitChannelControlView(self))
            self.add_view(RankChannelLeaderboardView(self, page=1))
        except Exception as cp_view_err:
            logger.warning(f"Không thể đăng ký Persistent Views cho CP Arena: {cp_view_err}")

        # Khởi chạy BanScheduler
        self.loop.create_task(self._start_ban_scheduler())
        self.loop.create_task(self._periodic_mod_cleanup())

        # Khởi chạy vòng lặp tự động sao lưu CSDL cục bộ (mỗi 6 tiếng) + sync 30s dirty-check lên Discord #database
        from services.backup_service import backup_service
        self.loop.create_task(backup_service.start_backup_loop(self))
        if not self._archive_task or self._archive_task.done():
            self._archive_task = self.loop.create_task(backup_service.start_archive_loop(self))

        # Khởi chạy Bot & Web API Bridge (cho phép Web kết nối và tương tác thời gian thực)
        if getattr(settings, "BOT_API_ENABLED", True):
            try:
                from services.api_bridge import BotAPIBridge
                self.api_bridge = BotAPIBridge(self)
                self.loop.create_task(self.api_bridge.start())
            except Exception as bridge_err:
                logger.warning(f"Lỗi khởi chạy Bot API Bridge: {bridge_err}")

        # ── Tối ưu GC: gom rác khởi động rồi "đóng băng" (freeze) các object tồn
        # tại lâu dài để vòng quét GC định kỳ không phải duyệt lại chúng nữa.
        # Giảm CPU nền đáng kể trên máy chủ yếu (VPS 0.35 core) khi bot chạy 24/7.
        try:
            gc.collect()
            gc.freeze()
            logger.info("🧊 [GC] Đã freeze các object khởi động — giảm chi phí quét rác định kỳ.")
        except Exception as gc_err:
            logger.debug(f"Không thể freeze GC: {gc_err}")

    async def _auto_setup_channels(self) -> None:
        """Tự động thiết lập và đăng bảng điều khiển giao diện tại các kênh cố định (tuần tự, tiết kiệm CPU)."""
        await self.wait_until_ready()
        if self._channels_setup_done:
            return
        self._channels_setup_done = True

        logger.info("⚡ Bắt đầu tự động thiết lập các kênh giao diện (Sequential Pipeline - Tiết kiệm CPU)...")

        async def run_setup(name: str, coro, timeout: float = 30.0) -> None:
            try:
                await asyncio.wait_for(coro, timeout=timeout)
                logger.info(f"✅ Đã làm mới xong kênh: {name}")
            except Exception as e:
                logger.warning(
                    f"⚠️ Lỗi khi thiết lập kênh {name}: {type(e).__name__} ({e or 'Timeout'})"
                )

        setup_items = []

        # 1/4. Document Intake & Classification
        doc_cog = self.get_cog("DocumentIntakeCog")
        if doc_cog and hasattr(doc_cog, "auto_setup_intake_channel"):
            setup_items.append(("#doc-intake", doc_cog.auto_setup_intake_channel(purge=False)))

        # 2/4. Document Search & Discovery
        search_doc_cog = self.get_cog("DocumentSearch")
        if search_doc_cog and hasattr(search_doc_cog, "auto_setup_search_channel"):
            setup_items.append(("#doc-search", search_doc_cog.auto_setup_search_channel(purge=False)))

        # 3/4. Link Scanner
        link_scanner_cog = self.get_cog("LinkScannerCog")
        if link_scanner_cog and hasattr(link_scanner_cog, "auto_setup_scanner_channel"):
            setup_items.append(("#link-scanner", link_scanner_cog.auto_setup_scanner_channel(purge=False)))

        # 4/4. Admin Command Guide (kênh hướng dẫn lệnh admin)
        help_cog = self.get_cog("Help")
        if help_cog and hasattr(help_cog, "auto_setup_admin_guide"):
            setup_items.append(("#admin-guide", help_cog.auto_setup_admin_guide(purge=False)))

        # 4b. Kênh #🔐・verify (Lấy mã xác minh đăng nhập Web 5 phút trong thư mục 1534145110642524250)
        web_verify_cog = self.get_cog("WebVerify")
        if web_verify_cog and hasattr(web_verify_cog, "auto_setup_verify_channel"):
            setup_items.append(("#🔐・verify", web_verify_cog.auto_setup_verify_channel(purge=False)))

        # 5. Đấu Trường Thi Đấu Tin Học (HyperHub CP Arena — tự động kích hoạt khi có kênh)
        cf_cog = self.get_cog("Codeforces")
        if cf_cog and hasattr(cf_cog, "auto_setup_cf_channel") and getattr(settings, "CF_ID", 0) > 0:
            setup_items.append(("#✅・accounts", cf_cog.auto_setup_cf_channel()))

        mode_cog = self.get_cog("ModeSelector")
        if mode_cog and hasattr(mode_cog, "auto_setup_chon_channel") and getattr(settings, "CHON_ID", 0) > 0:
            setup_items.append(("#📤・mode", mode_cog.auto_setup_chon_channel()))

        contest_cog = self.get_cog("Contest")
        if contest_cog and hasattr(contest_cog, "auto_setup_baitap_channel") and getattr(settings, "BAITAP_ID", 0) > 0:
            setup_items.append(("#📋・contest", contest_cog.auto_setup_baitap_channel()))

        sub_cog = self.get_cog("Submissions")
        if sub_cog and hasattr(sub_cog, "auto_setup_submit_channel") and getattr(settings, "SUBMIT_ID", 0) > 0:
            setup_items.append(("#📤・submit", sub_cog.auto_setup_submit_channel()))

        lb_cog = self.get_cog("Leaderboard")
        if lb_cog and hasattr(lb_cog, "auto_setup_rank_channel") and getattr(settings, "UP_RANK", 0) > 0:
            setup_items.append(("#✅・leaderboard", lb_cog.auto_setup_rank_channel()))

        duel_cog = self.get_cog("RankedDuelCog")
        if duel_cog and hasattr(duel_cog, "_auto_setup_ranked_channel") and getattr(settings, "RANKED_CHANNEL_ID", 0) > 0:
            setup_items.append(("#📋・ranked", duel_cog._auto_setup_ranked_channel()))

        for name, coro in setup_items:
            await run_setup(name, coro)
            await asyncio.sleep(1.0)  # Giãn cách 1 giây để CPU không bị dồn nén trên server 0.35 core

        logger.info(f"⚡ Hoàn tất thiết lập toàn bộ {len(setup_items)} kênh giao diện với 0% CPU nghẽn!")


    async def _start_ban_scheduler(self) -> None:
        await self.wait_until_ready()
        try:
            await self.scheduler.start()
        except Exception as e:
            logger.warning(f"Lỗi khi khởi chạy BanScheduler: {e}")

    async def _periodic_mod_cleanup(self) -> None:
        await self.wait_until_ready()
        while not self.is_closed():
            try:
                await self.moderation.cleanup_old_records(days=30)
            except Exception as e:
                logger.warning(f"Lỗi khi dọn dẹp moderation logs: {e}")
            await asyncio.sleep(86400)

    async def on_error(self, event_method: str, *args: Any, **kwargs: Any) -> None:
        """Ghi nhận lỗi sự kiện toàn cục."""
        logger.error(f"Lỗi không xử lý trong sự kiện '{event_method}'", exc_info=True)

    async def on_ready(self) -> None:
        """Kích hoạt khi bot kết nối thành công với Discord."""
        user_tag = f"{self.user.name}#{self.user.discriminator}" if self.user else "Bot"
        logger.info("==================================================")
        logger.info(
            f"🟢 Bot đã đăng nhập thành công: {user_tag} (ID: {self.user.id if self.user else 'Không rõ'})"
        )
        logger.info(f"🟢 Đang kết nối trên {len(self.guilds)} Máy chủ Discord.")
        logger.info(f"🟢 ID Bot Owner: {settings.OWNER_ID}")
        logger.info("==================================================")

        # Thiết lập trạng thái hoạt động trực quan
        activity = discord.Activity(
            type=discord.ActivityType.watching,
            name="Orbit | Vietnam",
        )
        await self.change_presence(status=discord.Status.online, activity=activity)

        # Tự động đồng bộ tên Máy chủ Discord, Avatar Bot & Icon Server sang thương hiệu "Orbit | Vietnam"
        asyncio.create_task(self._auto_sync_logo_and_branding())

        # Chặn lặp tác vụ khởi động khi bot reconnect Gateway (tránh spike CPU)
        if self._ready_initialized:
            logger.info("🟢 Bot đã kết nối lại Gateway Discord (Reconnected). Giữ nguyên trạng thái kênh và bộ nhớ.")
            return
        self._ready_initialized = True

        # Gửi thông báo khởi động và link Vercel vào kênh đồng bộ 1536199276273860638
        from services.system_sync_service import system_sync_service
        asyncio.create_task(system_sync_service.send_startup_announcement(self))
        asyncio.create_task(system_sync_service.start_periodic_update_checker(self))

        # Khởi chạy cập nhật các kênh và tự động cấp Role Thành viên (Học sinh) trong background task
        asyncio.create_task(self._auto_setup_channels())
        asyncio.create_task(self._auto_assign_member_roles())

        # [ARCHIVED] AI Worker sinh đề Ranked — đã lưu trữ tại archived/duel_arena/
        # asyncio.create_task(problem_worker.start(self))

    async def _auto_sync_logo_and_branding(self) -> None:
        """Tự động đồng bộ tên Server ('Orbit | Vietnam'), Avatar Bot và Icon Server từ LOGO_ID.png (1 lần theo SHA-256)."""
        import hashlib
        from pathlib import Path

        for g in self.guilds:
            try:
                if g.id == 1532265330079174697 and g.name != "Orbit | Vietnam":
                    await g.edit(name="Orbit | Vietnam", reason="Đồng bộ thương hiệu Orbit | Vietnam")
                    logger.info(f"✨ Đã đồng bộ tên máy chủ Discord thành: Orbit | Vietnam ({g.id})")
                elif g.id == 1567904557076316250:
                    if g.name != "Orbit | Toán":
                        await g.edit(name="Orbit | Toán", reason="Đồng bộ thương hiệu CLB Orbit | Toán")
                    from scripts.setup_orbit_toan import setup_orbit_math_guild
                    res = await asyncio.to_thread(setup_orbit_math_guild, str(g.id))
                    logger.info(f"📐 Đã tự động thiết lập máy chủ CLB Orbit | Toán ({g.id}): {res.get('ok')}")
                elif "hyperhub" in g.name.lower() or "orbit | tin" in g.name.lower():
                    await self._setup_hyperhub_guild_and_panels(g)
            except Exception as ge:
                logger.debug(f"Không thể đồng bộ guild {g.id}: {ge}")

        bot_dir = Path(__file__).resolve().parent
        logo_path = bot_dir / "LOGO_ID.png"
        hash_file = bot_dir / ".logo_synced_hash"
        if not logo_path.exists():
            return

        try:
            logo_bytes = logo_path.read_bytes()
            current_hash = hashlib.sha256(logo_bytes).hexdigest()
            synced_hash = hash_file.read_text(encoding="utf-8").strip() if hash_file.exists() else ""
            if current_hash == synced_hash:
                return

            updated_any = False
            if self.user:
                try:
                    await self.user.edit(avatar=logo_bytes)
                    logger.info("🎨 Đã tự động cập nhật Avatar Bot Discord sang LOGO_ID.png mới!")
                    updated_any = True
                except Exception as av_err:
                    logger.warning(f"Không thể cập nhật Avatar Bot (có thể do giới hạn tần suất Discord): {av_err}")

            for g in self.guilds:
                if "Orbit" in g.name or g.id == 1532265330079174697:
                    try:
                        await g.edit(icon=logo_bytes, reason="Đồng bộ logo mới Orbit | Vietnam")
                        logger.info(f"🎨 Đã tự động cập nhật Icon Máy chủ Discord '{g.name}' ({g.id}) sang LOGO_ID.png mới!")
                        updated_any = True
                    except Exception as ic_err:
                        logger.warning(f"Không thể cập nhật Icon máy chủ {g.id}: {ic_err}")

            if updated_any:
                hash_file.write_text(current_hash, encoding="utf-8")
        except Exception as e:
            logger.debug(f"Lỗi đồng bộ logo tự động: {e}")

    async def _auto_assign_member_roles(self) -> None:
        """Tự động kiểm tra và cấp Role '🌱 Học sinh' (MEMBER_ROLE_ID) cho toàn bộ thành viên hiện có trên Server."""
        # Mặc định TẮT quét hàng loạt lúc khởi động để bảo vệ CPU 0.35 core.
        # Thành viên mới vào server đã được gán 100% tự động qua sự kiện on_member_join.
        if not getattr(settings, "AUTO_ASSIGN_EXISTING_MEMBERS_ON_STARTUP", False):
            return

        member_role_id = settings.MEMBER_ROLE_ID
        if not member_role_id or member_role_id <= 0:
            return

        await self.wait_until_ready()
        for guild in self.guilds:
            member_role = guild.get_role(member_role_id)
            if not member_role:
                logger.warning(
                    f"Không tìm thấy Role Thành viên (ID: {member_role_id}) trên server {guild.name}"
                )
                continue

            assigned_count = 0
            for member in guild.members:
                if not member.bot and member_role not in member.roles:
                    try:
                        await member.add_roles(
                            member_role,
                            reason="Tự động cấp Role Thành Viên Mặc Định (🌱 Học sinh)",
                        )
                        assigned_count += 1
                        await asyncio.sleep(0.5)  # Tránh chạm Rate Limit Discord API
                    except Exception as e:
                        logger.warning(
                            f"Không thể gán role học sinh cho {member} ({member.id}): {e}"
                        )

            if assigned_count > 0:
                logger.info(
                    f"✅ Đã tự động cấp Role '🌱 Học sinh' cho {assigned_count} thành viên trên Server {guild.name}."
                )

    async def close(self) -> None:
        """Xử lý đóng tiến trình và giải phóng tài nguyên an toàn khi tắt bot."""
        logger.info("Đang bắt đầu quá trình tắt bot an toàn...")

        # Dừng worker sync Discord trước khi đóng SQLite
        if self._archive_task and not self._archive_task.done():
            self._archive_task.cancel()
            try:
                await self._archive_task
            except asyncio.CancelledError:
                pass
            except Exception:
                pass

        # Đóng toàn bộ database và HTTP session
        try:
            await self.db.close()
        except Exception:
            pass
        await close_db_engine()
        await super().close()
        logger.info("Đã tắt bot và giải phóng tài nguyên hoàn tất.")

    async def _setup_hyperhub_guild_and_panels(self, guild: discord.Guild) -> None:
        """Tự động dựng máy chủ HyperHub (CLB Tin Học + Đấu Trường Thi Đấu) và khởi tạo 6 trạm tương tác."""
        try:
            from scripts.setup_hyperhub_tin import setup_hyperhub_guild
            res = await asyncio.to_thread(setup_hyperhub_guild, str(guild.id))
            logger.info(f"💻 Đã tự động thiết lập máy chủ HyperHub | Orbit Tin Học ({guild.id}): {res.get('ok')}")
            await asyncio.sleep(1.5)
            for cog_name, method_name in [
                ("Codeforces", "auto_setup_cf_channel"),
                ("ModeSelector", "auto_setup_chon_channel"),
                ("Contest", "auto_setup_baitap_channel"),
                ("Submissions", "auto_setup_submit_channel"),
                ("Leaderboard", "auto_setup_rank_channel"),
                ("RankedDuelCog", "_auto_setup_ranked_channel"),
            ]:
                cog_obj = self.get_cog(cog_name)
                if cog_obj and hasattr(cog_obj, method_name):
                    try:
                        await getattr(cog_obj, method_name)()
                        await asyncio.sleep(1.0)
                    except Exception as ce:
                        logger.warning(f"Lỗi khởi tạo panel {cog_name}.{method_name}: {ce}")
        except Exception as e:
            logger.error(f"Lỗi khi tự động thiết lập HyperHub ({guild.id}): {e}")

    async def on_guild_join(self, guild: discord.Guild) -> None:
        """Tự động thiết lập cấu trúc kênh & role khi Bot được mời vào máy chủ CLB Orbit | Toán hoặc HyperHub."""
        logger.info(f"🎉 Bot vừa tham gia máy chủ mới: {guild.name} (ID: {guild.id})")
        if guild.id == 1567904557076316250:
            try:
                if guild.name != "Orbit | Toán":
                    await guild.edit(name="Orbit | Toán", reason="Đồng bộ thương hiệu CLB Orbit | Toán")
            except Exception:
                pass
            try:
                from scripts.setup_orbit_toan import setup_orbit_math_guild
                res = await asyncio.to_thread(setup_orbit_math_guild, str(guild.id))
                logger.info(f"✅ Đã hoàn tất dựng tự động CLB Orbit | Toán ({guild.id}): {res}")
            except Exception as e:
                logger.error(f"Lỗi khi tự động thiết lập CLB Orbit | Toán: {e}")
        elif "hyperhub" in guild.name.lower() or "tin" in guild.name.lower():
            await self._setup_hyperhub_guild_and_panels(guild)

    async def on_member_join(self, member: discord.Member) -> None:
        """Tự động gán Role '🌱 Học sinh' / '🎓 Học Sinh' (và '⭐ T8 - Ranked' tại HyperHub) cho thành viên mới."""
        if member.bot:
            return

        roles_to_add = []

        if member.guild.id != 1532265330079174697:
            # Các CLB chuyên môn Orbit (Orbit | Toán, HyperHub, Văn, Anh, ...): tự động gán role chính "🎓 Học Sinh"
            hs_role = discord.utils.find(
                lambda r: "học sinh" in r.name.lower(),
                member.guild.roles,
            )
            if hs_role and hs_role not in member.roles:
                roles_to_add.append(hs_role)
            # Nếu là máy chủ HyperHub (có role T8 - Ranked), tự động cấp thêm bậc khởi đầu ⭐ T8 - Ranked
            t8_role = discord.utils.find(
                lambda r: "t8 - ranked" in r.name.lower(),
                member.guild.roles,
            )
            if t8_role and t8_role not in member.roles:
                roles_to_add.append(t8_role)
        elif settings.MEMBER_ROLE_ID and settings.MEMBER_ROLE_ID > 0:
            member_role = member.guild.get_role(settings.MEMBER_ROLE_ID)
            if member_role and member_role not in member.roles:
                roles_to_add.append(member_role)

        if roles_to_add:
            try:
                await member.add_roles(
                    *roles_to_add,
                    reason="Tự động gán Role Thành Viên (🌱 Học sinh) & Rank T8 (Tân Binh) khi vào server",
                )
                logger.info(
                    f"Đã tự động gán {[r.name for r in roles_to_add]} cho thành viên mới: {member} (ID: {member.id})"
                )
            except discord.Forbidden:
                logger.error(
                    f"Thiếu quyền quản lý roles để gán cho {member} (ID: {member.id})"
                )
            except Exception as e:
                logger.error(f"Lỗi khi gán roles cho {member}: {e}", exc_info=True)


# Khởi tạo instance Bot
bot = CompetitiveProgrammingBot()


@bot.tree.error
async def on_app_command_error(
    interaction: discord.Interaction, error: discord.app_commands.AppCommandError
) -> None:
    """Xử lý lỗi tập trung cho toàn bộ Slash Commands."""
    logger.error(
        f"Lỗi lệnh Slash /{interaction.command.name if interaction.command else 'Unknown'}: {error}"
    )

    if isinstance(error, discord.app_commands.CommandOnCooldown):
        msg = f"⏳ Bạn đang thao tác quá nhanh! Vui lòng thử lại sau `{error.retry_after:.1f}` giây."
    elif isinstance(error, discord.app_commands.MissingPermissions):
        msg = "❌ Bạn không đủ quyền hạn trên máy chủ để thực hiện lệnh này!"
    elif isinstance(error, discord.app_commands.CheckFailure):
        msg = "❌ Bạn không đáp ứng điều kiện để sử dụng lệnh này (Yêu cầu quyền Admin/Owner hoặc cấp bậc tương ứng)!"
    else:
        msg = f"❌ Đã xảy ra lỗi khi thực thi lệnh: `{error}`"

    embed = error_embed("LỖI THỰC THI LỆNH", msg)

    # Interaction có thể đã hết hạn (event loop bận > 3s, user spam click...).
    # Trường hợp này không gửi được nữa -> chỉ log, tránh spam lỗi 10062.
    try:
        if interaction.is_expired():
            logger.warning(
                f"Interaction /{interaction.command.name if interaction.command else 'Unknown'} "
                "đã hết hạn, bỏ qua thông báo lỗi."
            )
            return
        if interaction.response.is_done():
            await interaction.followup.send(embed=embed, ephemeral=True)
        else:
            await interaction.response.send_message(embed=embed, ephemeral=True)
    except discord.NotFound as e:
        if getattr(e, "code", None) == 10062:
            logger.warning(
                f"Interaction /{interaction.command.name if interaction.command else 'Unknown'} "
                "unknown (10062), bỏ qua thông báo lỗi."
            )
        else:
            logger.error(f"Không thể gửi thông báo lỗi: {e}")
    except Exception as e:
        logger.error(f"Không thể gửi thông báo lỗi: {e}")


def _ensure_single_instance() -> bool:
    """Chốt single-instance: nếu đã có bot khác đang chạy thì từ chối khởi động.
    Trả về True nếu được phép chạy tiếp (đã ghi lockfile)."""
    import atexit

    lock_path = Path("data/bot.lock")
    try:
        lock_path.parent.mkdir(parents=True, exist_ok=True)
        if lock_path.exists():
            try:
                old_pid = int(lock_path.read_text("utf-8").strip() or "0")
            except (ValueError, OSError):
                old_pid = 0
            if old_pid > 0:
                alive = False
                try:
                    import psutil
                    if psutil.pid_exists(old_pid):
                        try:
                            cmd = " ".join(psutil.Process(old_pid).cmdline() or []).lower()
                            alive = "bot.py" in cmd
                        except Exception:
                            alive = False
                except Exception:
                    alive = False
                if alive:
                    logger.critical(
                        f"Đã có Bot khác đang chạy (PID {old_pid}). "
                        "Từ chối khởi động instance thứ 2 để tránh tranh port 8080 / Discord session. "
                        "Hãy tắt bot cũ (stop_hyperhub.bat hoặc Task Manager) rồi bật lại."
                    )
                    return False
            # Chốt phụ: port API đã bị giữ thì chắc chắn có instance khác
            try:
                import socket
                probe_port = int(getattr(settings, "BOT_API_PORT", 8080) or 8080)
                with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
                    s.settimeout(2)
                    if s.connect_ex(("127.0.0.1", probe_port)) == 0:
                        logger.critical(
                            f"Port {probe_port} đã bị chiếm (có thể do bot cũ chưa tắt). "
                            "Từ chối khởi động để tránh lỗi bind 10048."
                        )
                        return False
            except Exception:
                pass
            try:
                lock_path.unlink()
            except OSError:
                pass
        lock_path.write_text(str(os.getpid()), encoding="utf-8")

        def _release_lock() -> None:
            try:
                if lock_path.exists():
                    try:
                        if int(lock_path.read_text("utf-8").strip() or "0") == os.getpid():
                            lock_path.unlink()
                    except (ValueError, OSError):
                        pass
            except Exception:
                pass

        atexit.register(_release_lock)
        return True
    except Exception as e:
        logger.warning(f"Không thể kiểm tra single-instance lock: {e} (vẫn cho chạy tiếp)")
        return True


def main() -> None:
    """Hàm khởi chạy chính của tiến trình Bot."""
    # Chế độ headless (pythonw / service / task ẩn): không có console →
    # mọi print() của lib bên thứ 3 sẽ crash nếu stdout=None. Chặn từ đầu.
    try:
        if sys.stdout is None or sys.stderr is None:
            devnull = open(os.devnull, "w")
            if sys.stdout is None:
                sys.stdout = devnull
            if sys.stderr is None:
                sys.stderr = devnull
    except Exception:
        pass

    token = settings.DISCORD_TOKEN
    if not token or token.strip() == "":
        logger.critical(
            "Không tìm thấy biến DISCORD_TOKEN trong cấu hình (.env). Bot không thể khởi động!"
        )
        sys.exit(1)

    if not _ensure_single_instance():
        sys.exit(2)

    try:
        bot.run(token, log_handler=None)
    except KeyboardInterrupt:
        logger.info("Đã nhận tín hiệu dừng (Ctrl+C). Bot đã tắt an toàn.")
    except discord.LoginFailure:
        logger.critical(
            "DISCORD_TOKEN không hợp lệ hoặc đã bị vô hiệu hóa! Vui lòng kiểm tra lại token trong file .env."
        )
        sys.exit(1)
    except Exception as e:
        logger.critical(f"Lỗi nghiêm trọng khi chạy Bot: {e}", exc_info=True)
        sys.exit(1)
    finally:
        # Thoát tiến trình ngay lập tức trên 1 lần Ctrl+C mà không bị kẹt luồng nền
        os._exit(0)


if __name__ == "__main__":
    main()
