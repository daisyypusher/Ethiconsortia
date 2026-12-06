import os
import unittest

os.environ.setdefault("DATABASE_URL", "postgresql://test:test@127.0.0.1:5432/test")

from app.room_admin import SubRoomIn, SubRoomRenameIn


class SubRoomCustomizationTests(unittest.TestCase):
    def test_create_accepts_custom_symbol_and_emoji(self):
        body = SubRoomIn(name="General", kind="text", channel_symbol="💬", emoji="✨")
        self.assertEqual(body.channel_symbol, "💬")
        self.assertEqual(body.emoji, "✨")

    def test_create_defaults_to_kind_specific_symbol_fallback(self):
        body = SubRoomIn(name="Announcements", kind="announcement")
        self.assertEqual(body.channel_symbol, "")
        self.assertEqual(body.emoji, "")

    def test_existing_sub_room_can_be_customized_without_renaming(self):
        body = SubRoomRenameIn(channel_symbol="📣", emoji="📌")
        self.assertEqual(body.model_dump(exclude_unset=True),
                         {"channel_symbol": "📣", "emoji": "📌"})

    def test_custom_fields_are_length_limited(self):
        with self.assertRaises(ValueError):
            SubRoomRenameIn(channel_symbol="x" * 17)


if __name__ == "__main__":
    unittest.main()
