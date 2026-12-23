"""Unit tests for chunk_archive offload (split/limit/path safety). No network, no Discord."""

import os
import sys
import unittest
from types import SimpleNamespace
import discord

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from services.chunk_archive import find_local_file, get_chunk_size_limit, split_bytes, is_archive_channel_private


class TestChunkArchive(unittest.TestCase):
    def test_archive_denies_nonstaff_role_even_when_everyone_is_hidden(self):
        everyone = SimpleNamespace(id=1, permissions=discord.Permissions.none())
        student = SimpleNamespace(id=2, permissions=discord.Permissions.none())
        admin = SimpleNamespace(id=3, permissions=discord.Permissions(administrator=True))
        visible = {1: False, 2: True, 3: True}
        channel = SimpleNamespace(
            guild=SimpleNamespace(roles=[everyone, student, admin], default_role=everyone, owner_id=10, me=None),
            overwrites={}, permissions_for=lambda role: discord.Permissions(view_channel=visible[role.id]),
        )
        self.assertFalse(is_archive_channel_private(channel))
        visible[2] = False
        self.assertTrue(is_archive_channel_private(channel))
        visible[1] = True
        self.assertFalse(is_archive_channel_private(channel))
        visible[1] = False
        channel.overwrites = {discord.Object(id=99): discord.PermissionOverwrite(view_channel=True)}
        self.assertFalse(is_archive_channel_private(channel))
        self.assertFalse(is_archive_channel_private(SimpleNamespace()))

    def test_chunk_size_limit_safe(self):
        limit = get_chunk_size_limit()
        # Da do thuc te: 20MiB OK, 24MB 413 -> chot 20.000.000
        self.assertEqual(limit, 20 * 1000 * 1000)

    def test_split_bytes_boundaries(self):
        data = bytes(range(256)) * 100  # 25600 bytes
        parts = split_bytes(data, 10000)
        self.assertEqual(len(parts), 3)
        self.assertTrue(all(len(p) <= 10000 for p in parts))
        self.assertEqual(b"".join(parts), data)

    def test_split_exact_multiple(self):
        data = b"x" * 20000
        parts = split_bytes(data, 10000)
        self.assertEqual(len(parts), 2)
        self.assertEqual(b"".join(parts), data)

    def test_split_smaller_than_chunk(self):
        data = b"abc"
        parts = split_bytes(data, 10000)
        self.assertEqual(parts, [b"abc"])

    def test_find_local_file_traversal_guard(self):
        # Ten file chua .. khong duoc thoat khoi uploads/
        self.assertIsNone(find_local_file(1, "../../bot.db"))
        self.assertIsNone(find_local_file(999999, "khong_ton_tai.pdf"))


if __name__ == "__main__":
    unittest.main()
