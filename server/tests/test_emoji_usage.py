import os
import unittest
from pathlib import Path

os.environ.setdefault("DATABASE_URL", "postgresql://test:test@127.0.0.1:5432/test")

from pydantic import ValidationError
from app.profile import EmojiUsageIn


class EmojiUsageTests(unittest.TestCase):
    def test_usage_payload_accepts_emoji(self):
        self.assertEqual(EmojiUsageIn(emoji="😂").emoji, "😂")

    def test_usage_payload_rejects_blank_emoji(self):
        with self.assertRaises(ValidationError):
            EmojiUsageIn(emoji=" ")

    def test_usage_payload_rejects_oversized_value(self):
        with self.assertRaises(ValidationError):
            EmojiUsageIn(emoji="x" * 17)

    def test_synced_usage_migration_is_private_and_indexed(self):
        migration = (Path(__file__).resolve().parents[1] / "migrations" /
                     "20261207_synced_emoji_usage.sql").read_text().lower()
        self.assertIn("create table if not exists user_emoji_usage", migration)
        self.assertIn("references users(user_id) on delete cascade", migration)
        self.assertIn("primary key (user_id, emoji)", migration)
        self.assertIn("user_emoji_usage_rank", migration)
        self.assertIn("alter table user_emoji_usage enable row level security", migration)
        self.assertIn("revoke all on table user_emoji_usage from anon, authenticated", migration)


if __name__ == "__main__":
    unittest.main()
