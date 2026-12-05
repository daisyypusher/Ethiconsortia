import os
import unittest

os.environ.setdefault("DATABASE_URL", "postgresql://test:test@127.0.0.1:5432/test")

from pydantic import ValidationError
from app.profile import RecentReactionIn, _clean_recent_emojis, _prepend_recent_emoji


class RecentReactionPreferenceTests(unittest.TestCase):
    def test_recent_emoji_is_moved_to_the_front_without_duplicates(self):
        self.assertEqual(
            _prepend_recent_emoji("😂", ["👍", "😂", "❤️"]),
            ["😂", "👍", "❤️"],
        )

    def test_recent_emoji_list_is_limited_to_three(self):
        self.assertEqual(
            _prepend_recent_emoji("🔥", ["👍", "❤️", "🎉"]),
            ["🔥", "👍", "❤️"],
        )

    def test_stored_preferences_are_cleaned_and_deduplicated(self):
        self.assertEqual(
            _clean_recent_emojis(["😀", "", "😀", "👍", "❤️", "🎉"]),
            ["😀", "👍", "❤️"],
        )

    def test_reaction_payload_rejects_blank_emoji(self):
        with self.assertRaises(ValidationError):
            RecentReactionIn(emoji="   ")

    def test_reaction_payload_rejects_oversized_emoji(self):
        with self.assertRaises(ValidationError):
            RecentReactionIn(emoji="x" * 17)


if __name__ == "__main__":
    unittest.main()
