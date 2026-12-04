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

    def test_filename_is_sanitized_before_moderation(self):
        self.assertEqual(
            chat_media._moderation_filename("folder/putang_ina-clip.mp4"),
            "putang ina clip mp4",
        )


if __name__ == "__main__":
    unittest.main()
