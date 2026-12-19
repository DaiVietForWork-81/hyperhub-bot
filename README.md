# Bot — Orbit | Vietnam Discord Bot

Discord bot học thuật & quản trị kho đề. Python 3.11+, discord.py, SQLite FTS5, Rust OCR core, Turso Cloud sync.

| Mục | Giá trị |
|-----|---------|
| Web live | https://orbit-psi-black.vercel.app |
| Discord guild | `Orbit | Vietnam` (`1532265330079174697`) |
| Chế độ | Zero-AI, tiết kiệm RAM, thuật toán xác định |

## Khởi chạy

```powershell
cd Bot
python bot.py      # Bot + API Bridge :8080
.\start_hyperhub.bat
.\stop_hyperhub.bat
```

## Cấu trúc

```
Bot/
├── bot.py           # Entrypoint, sync logo/tên server, nạp cogs
├── cogs/            # doc_intake, doc_search, study_practice, exam_generator, info_board, server_defense, link_scanner, admin, help
├── services/        # api_bridge, system_sync, gdrive_importer, backup
├── database/        # database.py (SQLite WAL+FTS5), turso_client.py (libSQL)
├── config/          # settings.py (.env)
├── utils/           # embeds.py, logger.py
└── rust/            # orbit_bot_rust (ocr, hashing, text, crypto)
```

## `.env` chính

`DISCORD_TOKEN`, `OWNER_ID`, `GUILD_ID`, `TURSO_DATABASE_URL`, `TURSO_AUTH_TOKEN`, `BOT_API_HOST/PORT`, `BOT_API_SECRET`, `EMBEDDING_ENABLED=false`.

> Không commit secret. Đổi `BOT_API_SECRET` trước khi expose Internet.

## Rust engine

```powershell
cargo build --release --features "ocr,hashing,text,crypto"
cargo test --features "ocr,hashing,text,crypto"   # 28 tests
```

## Vấn đề bảo mật (xem vault `70-Issues/Issues-Log.md`)

- ISSUE-008: Secrets hardcoded → rotate Turso token + BOT_API_SECRET + reset Discord token
- ISSUE-009: Pentest chuỗi leo thang → enforce HMAC, reject row thiếu signature, `BOT_API_HOST=127.0.0.1`

---