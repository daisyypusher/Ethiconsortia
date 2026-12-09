import os
import unittest

# The imported router modules construct a closed connection pool at import time.
# A dummy URL keeps these pure permission tests independent of a live database.
os.environ.setdefault("DATABASE_URL", "postgresql://test:test@127.0.0.1:5432/test")

from app.chat import _perms, resolve_mute_permission, resolve_role_permission
from app.room_admin import _can_manage_members, _can_manage_room_settings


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

    def test_host_bypasses_member_and_channel_permissions(self):
        host = {
            **self.member,
            "room_role": "host",
            "can_read_history": False,
            "can_send_messages": False,
        }
        locked_channel = {
            "everyone_read": False,
            "everyone_send": False,
            "everyone_upload": False,
        }
        self.assertEqual(_perms(host, False, locked_channel), (True, True, True))

    def test_room_ban_still_blocks_host_writes(self):
        host = {**self.member, "room_role": "host"}
        self.assertEqual(_perms(host, True, self.sub_room), (True, False, False))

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

    def test_host_member_management_uses_stored_permission(self):
        host = {"room_role": "host", "can_manage_members": False}
        self.assertFalse(_can_manage_members(host, False))
        self.assertTrue(_can_manage_members({**host, "can_manage_members": True}, False))

    def test_department_admin_bypasses_member_management_permission(self):
        self.assertTrue(_can_manage_members(None, True))

    def test_room_settings_permission_is_independent_of_member_management(self):
        member = {"room_role": "member", "can_manage_members": False, "can_manage_room_settings": True}
        self.assertTrue(_can_manage_room_settings(member, False))
        self.assertFalse(_can_manage_members(member, False))

    def test_room_member_without_room_settings_permission_cannot_manage_settings(self):
        member = {"room_role": "member", "can_manage_members": False, "can_manage_room_settings": False}
        self.assertFalse(_can_manage_room_settings(member, False))

    def test_host_and_department_admin_can_manage_room_settings(self):
        self.assertTrue(_can_manage_room_settings(
            {"room_role": "host", "can_manage_room_settings": False}, False))
        self.assertTrue(_can_manage_room_settings(None, True))




class SubRoomMutePermissionTests(unittest.TestCase):
    def test_new_rooms_deny_mute_by_default(self):
        self.assertFalse(resolve_mute_permission(
            "student", [], False, kind="text"))
        self.assertFalse(resolve_mute_permission(
            "professor", [], False, kind="text"))

    def test_builtin_role_default_applies_when_no_higher_override_exists(self):
        self.assertTrue(resolve_mute_permission(
            "professor", [], True, kind="text"))
        self.assertFalse(resolve_mute_permission(
            "student", [], False, kind="text"))

    def test_custom_role_overrides_builtin_default(self):
        self.assertTrue(resolve_mute_permission(
            "student", [True], False, kind="text"))
        self.assertFalse(resolve_mute_permission(
            "professor", [False], True, kind="text"))

    def test_custom_role_deny_wins_when_roles_conflict(self):
        self.assertFalse(resolve_mute_permission(
            "student", [True, False], True, kind="text"))

    def test_administrators_bypass_mute_restrictions_in_their_department(self):
        self.assertTrue(resolve_mute_permission(
            "admin", [False], False, kind="text", is_admin=True))

    def test_admin_account_outside_its_department_does_not_bypass_mute_restrictions(self):
        self.assertFalse(resolve_mute_permission(
            "admin", [False], False, kind="text", is_admin=False))

    def test_account_admin_outside_assigned_department_does_not_bypass_room_permissions(self):
        admin = {
            "room_role": "member", "account_role": "admin",
            "is_dept_admin": False, "is_member": True,
            "can_read_history": False, "can_send_messages": False,
            "is_archived": False,
        }
        locked = {"everyone_read": False, "everyone_send": False, "everyone_upload": False}
        self.assertEqual(_perms(admin, False, locked), (False, False, False))

    def test_supervisor_bypasses_room_permissions_only_in_assigned_department(self):
        supervisor = {
            "room_role": "admin", "account_role": "supervisor",
            "is_dept_admin": True, "is_member": False,
            "can_read_history": False, "can_send_messages": False,
            "is_archived": False,
        }
        locked = {"everyone_read": False, "everyone_send": False, "everyone_upload": False}
        self.assertEqual(_perms(supervisor, False, locked), (True, True, True))
        supervisor["is_dept_admin"] = False
        self.assertEqual(_perms(supervisor, False, locked), (False, False, False))

    def test_role_permissions_inherit_when_unset(self):
        self.assertTrue(resolve_role_permission(True, [None, None]))
        self.assertFalse(resolve_role_permission(False, [None, None]))

    def test_role_permission_deny_wins(self):
        self.assertFalse(resolve_role_permission(True, [True, False]))

    def test_individual_permission_overrides_roles(self):
        self.assertTrue(resolve_role_permission(False, [False], True))
        self.assertFalse(resolve_role_permission(True, [True], False))

    def test_announcement_subrooms_can_never_be_muted(self):
        self.assertFalse(resolve_mute_permission(
            "admin", [True], True, kind="announcement"))

    def test_builtin_mute_permission_lookup_is_scoped_to_current_member(self):
        source = (os.path.dirname(__file__) + "/../app/chat.py")
        with open(source, encoding="utf-8") as file:
            chat_source = file.read()
        self.assertIn("where base_role.room_id=rm.room_id", chat_source)
        self.assertIn("and base_role.user_id=rm.user_id", chat_source)


if __name__ == "__main__":
    unittest.main()
