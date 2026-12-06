import os
import unittest

os.environ.setdefault("DATABASE_URL", "postgresql://test:test@127.0.0.1:5432/test")

from pydantic import ValidationError
from app.room_admin import SubRoomIn, SubRoomRenameIn


class SubRoomCustomizationTests(unittest.TestCase):
    def test_create_accepts_numbers_emoji_and_styled_unicode(self):
        name = "Room 101 ✨ 𝓢𝓽𝓾𝓭𝔂"
        body = SubRoomIn(name=name, kind="text")
        self.assertEqual(body.name, name)
        self.assertEqual(body.kind, "text")

    def test_create_defaults_to_text_without_symbol_or_emoji_fields(self):
        body = SubRoomIn(name="Announcements 2026")
        self.assertEqual(body.kind, "text")
        self.assertFalse(hasattr(body, "channel_symbol"))
        self.assertFalse(hasattr(body, "emoji"))

    def test_rename_accepts_only_a_name(self):
        name = "📚 Study 2 · 𝕄𝕒𝕥𝕙"
        body = SubRoomRenameIn(name=name)
        self.assertEqual(body.model_dump(), {"name": name})

    def test_rename_rejects_channel_type_symbol_and_emoji_fields(self):
        for extra in (
            {"name": "General", "kind": "announcement"},
            {"name": "General", "channel_symbol": "#"},
            {"name": "General", "emoji": "✨"},
        ):
            with self.subTest(extra=extra):
                with self.assertRaises(ValidationError):
                    SubRoomRenameIn(**extra)

    def test_sub_room_names_remain_length_limited(self):
        with self.assertRaises(ValidationError):
            SubRoomRenameIn(name="x" * 51)


if __name__ == "__main__":
    unittest.main()
