import argparse
import os
import sys
import time

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

CAT_1_ID = "1534147129197723749"
CAT_2_ID = "1534147951797080174"
EXCLUDED_CHANNEL_IDS = {
    "1535278288828633138",  # Kênh nộp tài liệu
    "1556682296235393034",  # Kênh archive riêng tư (không mở VIEW_CHANNEL)
}

ROLE_EVERYONE_ID = "1532265330079174697"
ROLE_HOC_SINH_ID = "1532397716598948050"
ROLE_TEST_ID = "1549053772553256973"
ROLE_BOT_MAIN_ID = "1536308367231025252"
ROLE_BOT_MANAGED_ID = "1536308166927716446"

DENY_CHAT_BITS = (1 << 11) | (1 << 38) | (1 << 35) | (1 << 36)
ALLOW_READ_BITS = (1 << 10) | (1 << 16)
ALLOW_BOT_BITS = (1 << 10) | (1 << 16) | (1 << 11) | (1 << 15) | (1 << 14)


def set_channel_permission(requests_mod, headers: dict[str, str], ch_id: str, overwrite_id: str, allow_bits: int, deny_bits: int, target_type: int = 0) -> int:
    url = f"https://discord.com/api/v10/channels/{ch_id}/permissions/{overwrite_id}"
    payload = {"id": overwrite_id, "type": target_type, "allow": str(allow_bits), "deny": str(deny_bits)}
    return requests_mod.put(url, headers=headers, json=payload, timeout=15).status_code


def main() -> int:
    parser = argparse.ArgumentParser(description="Lock chat in selected categories (dry-run by default).")
    parser.add_argument("--guild-id", default="1532265330079174697", help="Target guild ID")
    parser.add_argument("--apply", action="store_true", help="Apply permission overwrites to Discord")
    args = parser.parse_args()

    if not args.apply:
        print(f"[DRY-RUN] Guild {args.guild_id}: would lock chat on categories {CAT_1_ID}, {CAT_2_ID} (excluding {sorted(EXCLUDED_CHANNEL_IDS)}).")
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

    r = requests.get(f"https://discord.com/api/v10/guilds/{args.guild_id}/channels", headers=headers, timeout=15)
    r.raise_for_status()
    channels = r.json()
    target_channels = [
        c for c in channels
        if str(c.get("id")) in (CAT_1_ID, CAT_2_ID) or str(c.get("parent_id")) in (CAT_1_ID, CAT_2_ID)
    ]

    for c in target_channels:
        c_id = str(c.get("id"))
        c_name = c.get("name")
        if c_id in EXCLUDED_CHANNEL_IDS:
            print(f"⭐ BỎ QUA: #{c_name} ({c_id})")
            continue
        st1 = set_channel_permission(requests, headers, c_id, ROLE_EVERYONE_ID, ALLOW_READ_BITS, DENY_CHAT_BITS)
        st2 = set_channel_permission(requests, headers, c_id, ROLE_HOC_SINH_ID, ALLOW_READ_BITS, DENY_CHAT_BITS)
        st3 = set_channel_permission(requests, headers, c_id, ROLE_TEST_ID, ALLOW_READ_BITS, DENY_CHAT_BITS)
        st4 = set_channel_permission(requests, headers, c_id, ROLE_BOT_MAIN_ID, ALLOW_BOT_BITS, 0)
        set_channel_permission(requests, headers, c_id, ROLE_BOT_MANAGED_ID, ALLOW_BOT_BITS, 0)
        print(f"🔒 #{c_name} ({c_id}): @everyone={st1}, Học sinh={st2}, Test={st3}, Bot={st4}")
        time.sleep(0.4)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
