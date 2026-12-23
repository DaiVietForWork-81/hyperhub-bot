import argparse
import os
import sys
import time

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

ROLES_TO_DELETE = [
    ("🏆RHT1", "1541025570010431518"),
    ("👑 HT1 - Freedom", "1534128842866950164"),
    ("💎MT1 - Freedom", "1534128844880220211"),
    ("🏆LT1 - Freedom", "1543471701373886525"),
    ("🔱HT2 - Freedom", "1543471743086100591"),
    ("⚜️MT2 - Freedom", "1543471762421973042"),
    ("🛡️LT2 - Freedom", "1543471773885009960"),
    ("💠T3 - Freedom", "1543471715420606474"),
    ("🔷T4 - Freedom", "1543471785138458714"),
    ("🔶T5 - Freedom", "1543471796458758144"),
    ("⭐T6 - Freedom", "1543471811012861953"),
    ("⭐T7 - Freedom", "1543471821603733605"),
    ("⭐T8 - Freedom", "1543471838619901973"),
]

TIER_SEPARATOR_ID = "1549766902652338177"

NEW_ROLES = [
    {"name": "🎓 Lớp 12", "color": 0xEF4444, "hoist": True},
    {"name": "📚 Lớp 11", "color": 0xF97316, "hoist": True},
    {"name": "📖 Lớp 10", "color": 0xF59E0B, "hoist": True},
    {"name": "✏️ Lớp 9", "color": 0x10B981, "hoist": True},
    {"name": "📐 Lớp 8", "color": 0x06B6D4, "hoist": True},
    {"name": "🔬 Lớp 7", "color": 0x3B82F6, "hoist": True},
    {"name": "🌱 Lớp 6", "color": 0x8B5CF6, "hoist": True},
]


def main() -> int:
    parser = argparse.ArgumentParser(description="Update Discord tier/grade roles (dry-run by default).")
    parser.add_argument("--guild-id", default="1532265330079174697", help="Target guild ID")
    parser.add_argument("--apply", action="store_true", help="Apply destructive mutations to Discord")
    args = parser.parse_args()

    if not args.apply:
        print(f"[DRY-RUN] Guild {args.guild_id}: would delete {len(ROLES_TO_DELETE)} roles, rename separator {TIER_SEPARATOR_ID}, create {len(NEW_ROLES)} roles.")
        print("Pass --apply to execute against Discord.")
        return 0

    import requests
    from dotenv import load_dotenv

    load_dotenv(r"D:\Project\Bot\.env")
    token = os.getenv("DISCORD_TOKEN") or os.getenv("BOT_TOKEN")
    if not token:
        print("Missing DISCORD_TOKEN / BOT_TOKEN", file=sys.stderr)
        return 1
    headers = {"Authorization": f"Bot {token}"}
    guild_id = args.guild_id

    print("=== 1. XÓA 13 ROLE TIER CŨ ===")
    for name, r_id in ROLES_TO_DELETE:
        url = f"https://discord.com/api/v10/guilds/{guild_id}/roles/{r_id}"
        res = requests.delete(url, headers=headers, timeout=15)
        if res.status_code in (200, 204):
            print(f"✅ Đã xóa: {name} (ID: {r_id})")
        elif res.status_code == 404:
            print(f"ℹ️ Không tồn tại / Đã xóa trước đó: {name}")
        else:
            print(f"❌ Lỗi khi xóa {name}: {res.status_code} - {res.text}")
        time.sleep(0.5)

    print("\n=== 2. ĐỔI TÊN SEPARATOR ROLE THÀNH '╭─── KHỐI LỚP ───╮' ===")
    sep_url = f"https://discord.com/api/v10/guilds/{guild_id}/roles/{TIER_SEPARATOR_ID}"
    res_sep = requests.patch(sep_url, headers=headers, json={"name": "╭─── KHỐI LỚP ───╮"}, timeout=15)
    print(f"Separator patch status: {res_sep.status_code}")

    print("\n=== 3. TẠO CÁC ROLE LỚP HỌC MỚI (Lớp 12 -> Lớp 6) ===")
    create_url = f"https://discord.com/api/v10/guilds/{guild_id}/roles"
    for r in NEW_ROLES:
        payload = {"name": r["name"], "color": r["color"], "hoist": r["hoist"], "mentionable": True}
        res = requests.post(create_url, headers=headers, json=payload, timeout=15)
        if res.status_code in (200, 201):
            data = res.json()
            print(f"✅ Đã tạo thành công: {data['name']} (ID: {data['id']})")
        else:
            print(f"❌ Lỗi tạo {r['name']}: {res.status_code} - {res.text}")
        time.sleep(0.5)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
