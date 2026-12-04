import os
import unittest

# The imported router modules construct a closed connection pool at import time.
# A dummy URL keeps these pure permission tests independent of a live database.
os.environ.setdefault("DATABASE_URL", "postgresql://test:test@127.0.0.1:5432/test")

from app.chat import _perms


class RoomPermissionTests(unittest.TestCase):
    def setUp(self):
        self.member = {
            "room_role": "member",
            "is_dept_admin": False,
            "is_member": True,
            "can_read_history": True,
            "can_send_messages": True,
            "is_archived": False,
        }
        self.sub_room = {
            "everyone_read": True,
            "everyone_send": True,
            "everyone_upload": True,
        }

    def test_host_obeys_stored_room_permissions(self):
        host = {
            **self.member,
            "room_role": "host",
            "can_read_history": False,
            "can_send_messages": False,
        }
        self.assertEqual(_perms(host, False, self.sub_room), (False, False, False))

    def test_host_bypasses_channel_overrides_when_room_permissions_allow(self):
        host = {**self.member, "room_role": "host"}
        locked_channel = {
            "everyone_read": False,
            "everyone_send": False,
            "everyone_upload": False,
        }
        self.assertEqual(_perms(host, False, locked_channel), (True, True, True))

    def test_department_admin_bypasses_channel_and_member_permissions(self):
        admin = {
            **self.member,
            "room_role": "admin",
            "is_dept_admin": True,
            "is_member": False,
            "can_read_history": False,
            "can_send_messages": False,
        }
        locked_channel = {
            "everyone_read": False,
            "everyone_send": False,
            "everyone_upload": False,
        }
        self.assertEqual(_perms(admin, False, locked_channel), (True, True, True))

    def test_room_ban_preserves_history_but_blocks_writes(self):
        self.assertEqual(_perms(self.member, True, self.sub_room), (True, False, False))

    def test_custom_role_permissions_are_scoped_to_the_channel(self):
        locked_channel = {
            "everyone_read": False,
            "everyone_send": False,
            "everyone_upload": False,
        }
        role_perms = [{"can_read": True, "can_send": True, "can_upload": False}]
        self.assertEqual(_perms(self.member, False, locked_channel, role_perms),
                         (True, True, False))

    def test_archived_room_is_read_only(self):
        archived = {**self.member, "is_archived": True}
        self.assertEqual(_perms(archived, False, self.sub_room), (True, False, False))


if __name__ == "__main__":
    unittest.main()
