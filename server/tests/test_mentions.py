import os
import unittest
from pathlib import Path

os.environ.setdefault("DATABASE_URL", "postgresql://test:test@127.0.0.1:5432/test")

from fastapi import HTTPException
from app import chat


class MentionValidationTests(unittest.TestCase):
    def test_valid_full_name_mention_is_accepted(self):
        mention = chat.MentionIn(user_id=7, start=6, end=15)
        chat._validate_mention_positions("Hello @John Doe", [mention], {7: "John Doe"})

    def test_mention_must_match_the_selected_member_name(self):
        mention = chat.MentionIn(user_id=7, start=6, end=9)
        with self.assertRaises(HTTPException):
            chat._validate_mention_positions("Hello @Jon", [mention], {7: "John Doe"})

    def test_mention_range_must_be_inside_the_message(self):
        mention = chat.MentionIn(user_id=7, start=6, end=30)
        with self.assertRaises(HTTPException):
            chat._validate_mention_positions("Hello @John Doe", [mention], {7: "John Doe"})

    def test_overlapping_mentions_are_rejected(self):
        mentions = [
            chat.MentionIn(user_id=7, start=0, end=9),
            chat.MentionIn(user_id=8, start=5, end=14),
        ]
        with self.assertRaises(HTTPException):
            chat._validate_mention_positions("@John Doe@Jane Doe", mentions,
                                             {7: "John Doe", 8: "Jane Doe"})

    def test_mentions_must_resolve_to_a_room_member(self):
        mention = chat.MentionIn(user_id=99, start=0, end=9)
        with self.assertRaises(HTTPException):
            chat._validate_mention_positions("@John Doe", [mention], {})

    def test_mention_suggestion_endpoint_includes_profile_avatar(self):
        source = (Path(__file__).resolve().parents[1] / "app" / "chat.py").read_text().lower()
        self.assertIn("u.avatar_path", source)
        self.assertIn("avatar_url = await signed_avatar_url(person[\"avatar_path\"])", source)

    def test_mention_member_name_survives_avatar_signing_failure(self):
        import asyncio
        from unittest.mock import AsyncMock, patch

        async def run():
            person = {
                "user_id": 7, "name": "Jordan Lee",
                "username": "jordan", "avatar_path": "avatars/7.png",
            }
            with patch.object(chat, "signed_avatar_url",
                              new=AsyncMock(side_effect=RuntimeError("storage unavailable"))):
                result = await chat._mention_person(person)
            self.assertEqual(result["name"], "Jordan Lee")
            self.assertEqual(result["username"], "jordan")
            self.assertIsNone(result["avatar_url"])

        asyncio.run(run())

    def test_username_index_is_case_sensitive_and_unique(self):
        schema = (Path(__file__).resolve().parents[1] / "schema.sql").read_text().lower()
        self.assertIn("create unique index users_username_exact on users (username)", schema)
        self.assertNotIn("users_username_lower", schema)
        self.assertIn("create unique index users_email_lower on users (lower(email))", schema)


class MentionMigrationTests(unittest.TestCase):
    def test_mentions_table_is_indexed_and_rls_enabled(self):
        migration = (Path(__file__).resolve().parents[1] / "migrations" /
                     "20261207_message_mentions.sql").read_text().lower()
        self.assertIn("create table if not exists message_mentions", migration)
        self.assertIn("references messages(message_id) on delete cascade", migration)
        self.assertIn("references users(user_id) on delete cascade", migration)
        self.assertIn("message_mentions_user_message", migration)
        self.assertIn("alter table message_mentions enable row level security", migration)


if __name__ == "__main__":
    unittest.main()
