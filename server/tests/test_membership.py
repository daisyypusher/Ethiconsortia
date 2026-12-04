import os
import unittest
from unittest.mock import AsyncMock, patch

os.environ.setdefault("DATABASE_URL", "postgresql://test:test@127.0.0.1:5432/test")

from fastapi import HTTPException
from app import chat


class FakeCursor:
    def __init__(self, row):
        self.row = row

    async def fetchone(self):
        return self.row


class FakeConnection:
    def __init__(self, member=None, bans=None):
        self.member = member
        self.bans = bans or {
            "room_banned": False,
            "department_banned": False,
            "is_archived": False,
        }

    async def execute(self, query, params=None):
        if "from room_members rm" in query:
            return FakeCursor(self.member)
        if "select exists (select 1 from room_bans" in query:
            return FakeCursor(self.bans)
        raise AssertionError(f"Unexpected query in membership test: {query}")


class RoomMembershipTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.member = {
            "room_role": "member",
            "can_send_messages": True,
            "can_read_history": True,
            "can_manage_members": False,
        }

    async def test_department_ban_denies_room_access(self):
        conn = FakeConnection(
            member=self.member,
            bans={"room_banned": False, "department_banned": True, "is_archived": False},
        )
        with patch.object(chat, "_is_dept_admin", new=AsyncMock(return_value=False)):
            with self.assertRaises(HTTPException) as error:
                await chat._member(conn, 7, 12)
        self.assertEqual(error.exception.status_code, 403)

    async def test_room_ban_preserves_read_access_but_blocks_writes(self):
        conn = FakeConnection(
            member=self.member,
            bans={"room_banned": True, "department_banned": False, "is_archived": False},
        )
        with patch.object(chat, "_is_dept_admin", new=AsyncMock(return_value=False)):
            member, banned = await chat._member(conn, 7, 12)
        self.assertTrue(banned)
        access = chat._perms(
            member,
            banned,
            {"everyone_read": True, "everyone_send": True, "everyone_upload": True},
        )
        self.assertEqual(access, (True, False, False))

    async def test_department_admin_can_access_without_room_membership(self):
        conn = FakeConnection(
            member=None,
            bans={"room_banned": False, "department_banned": False, "is_archived": False},
        )
        with patch.object(chat, "_is_dept_admin", new=AsyncMock(return_value=True)):
            member, banned = await chat._member(conn, 7, 12)
        self.assertFalse(banned)
        self.assertFalse(member["is_member"])
        self.assertTrue(member["is_dept_admin"])

    async def test_nonmember_without_department_admin_access_is_denied(self):
        conn = FakeConnection(member=None)
        with patch.object(chat, "_is_dept_admin", new=AsyncMock(return_value=False)):
            with self.assertRaises(HTTPException) as error:
                await chat._member(conn, 7, 12)
        self.assertEqual(error.exception.status_code, 403)


if __name__ == "__main__":
    unittest.main()
