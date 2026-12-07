import os
import unittest
from unittest.mock import AsyncMock, patch

os.environ.setdefault("DATABASE_URL", "postgresql://test:test@127.0.0.1:5432/test")

from fastapi import HTTPException
from app import chat_media


class FakeCursor:
    def __init__(self, row):
        self.row = row

    async def fetchone(self):
        return self.row


class FakeConnection:
    async def execute(self, query, params=None):
        if "from dm_messages" in query:
            return FakeCursor({"thread_id": 7})
        return FakeCursor({"sub_room_id": 7})


class ChatMediaAuthorizationTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.conn = FakeConnection()

    def test_reaction_rows_group_by_emoji_and_identify_current_user(self):
        rows = [
            {"emoji": "😢", "user_id": 2, "full_name": "Alex Rivera", "username": "alex", "avatar_path": "avatars/alex.webp"},
            {"emoji": "😢", "user_id": 3, "full_name": "Sam Lee", "username": "sam", "avatar_path": None},
            {"emoji": "❤️", "user_id": 2, "full_name": "Alex Rivera", "username": "alex", "avatar_path": "avatars/alex.webp"},
        ]
        result = chat_media._group_reaction_rows(rows, 2)
        self.assertEqual([item["emoji"] for item in result], ["😢", "❤️"])
        self.assertEqual(result[0]["count"], 2)
        self.assertTrue(result[0]["mine"])
        self.assertEqual(
            result[0]["reactors"],
            [
                {"name": "Alex Rivera", "avatar_path": "avatars/alex.webp", "mine": True},
                {"name": "Sam Lee", "avatar_path": None, "mine": False},
            ],
        )
        self.assertEqual(result[1]["reactors"], [{"name": "Alex Rivera", "avatar_path": "avatars/alex.webp", "mine": True}])

    async def test_room_reaction_requires_send_permission(self):
        with patch.object(
            chat_media, "_access",
            new=AsyncMock(return_value={"can_read": True, "can_send": False}),
        ):
            with self.assertRaises(HTTPException) as error:
                await chat_media._reaction_access(self.conn, 10, 2, False)
        self.assertEqual(error.exception.status_code, 403)

    async def test_dm_reaction_requires_an_active_sendable_thread(self):
        with patch.object(
            chat_media, "_thread",
            new=AsyncMock(return_value={"can_send": False}),
        ):
            with self.assertRaises(HTTPException) as error:
                await chat_media._reaction_access(self.conn, 10, 2, True)
        self.assertEqual(error.exception.status_code, 403)

    async def test_dm_participant_can_react_when_thread_is_sendable(self):
        with patch.object(
            chat_media, "_thread",
            new=AsyncMock(return_value={"can_send": True}),
        ):
            result = await chat_media._reaction_access(self.conn, 10, 2, True)
        self.assertEqual(result, "dm_message_reactions")

    def test_combined_message_attachments_have_a_100mb_cap(self):
        limit = chat_media.MESSAGE_TOTAL_LIMIT
        chat_media._check_message_total_size(limit - 1, 1)
        with self.assertRaises(HTTPException) as error:
            chat_media._check_message_total_size(limit - 1, 2)
        self.assertEqual(error.exception.status_code, 413)

    def test_filename_is_sanitized_before_moderation(self):
        self.assertEqual(
            chat_media._moderation_filename("folder/putang_ina-clip.mp4"),
            "putang ina clip mp4",
        )


if __name__ == "__main__":
    unittest.main()
