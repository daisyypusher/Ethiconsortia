import os
import unittest
from unittest.mock import AsyncMock, patch

os.environ.setdefault("DATABASE_URL", "postgresql://test:test@127.0.0.1:5432/test")

from fastapi import HTTPException
from app.dm import _thread


class Cursor:
    def __init__(self, row):
        self.row = row

    async def fetchone(self):
        return self.row


class Connection:
    async def execute(self, *_args):
        return Cursor({
            "thread_id": 81,
            "room_id": 12,
            "user_a": 100,
            "user_b": 200,
        })


class DepartmentDMAdminTests(unittest.IsolatedAsyncioTestCase):
    async def test_department_admin_can_read_nonparticipant_dm_read_only(self):
        member = {
            "room_role": "admin",
            "can_send_messages": False,
            "can_read_history": True,
            "can_manage_members": True,
            "is_member": False,
            "is_dept_admin": True,
            "is_archived": False,
        }
        with patch("app.dm._is_dept_admin", new=AsyncMock(return_value=True)), \
             patch("app.dm._member", new=AsyncMock(return_value=(member, False))):
            access = await _thread(Connection(), 81, 999)

        self.assertTrue(access["admin_view"])
        self.assertFalse(access["can_send"])
        self.assertFalse(access["can_upload"])
        self.assertEqual(access["thread"]["room_id"], 12)

    async def test_non_admin_nonparticipant_cannot_read_dm(self):
        with patch("app.dm._is_dept_admin", new=AsyncMock(return_value=False)):
            with self.assertRaises(HTTPException) as error:
                await _thread(Connection(), 81, 999)

        self.assertEqual(error.exception.status_code, 404)


if __name__ == "__main__":
    unittest.main()
