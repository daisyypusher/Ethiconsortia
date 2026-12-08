from pathlib import Path
import unittest
from datetime import datetime, timedelta, timezone

from app.presence import notifications_enabled, resolve_presence_status


class PresenceTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 7, 12, 0, tzinfo=timezone.utc)

    def test_automatic_presence_is_online_while_recently_active(self):
        self.assertEqual(resolve_presence_status(
            active=True, last_active_at=self.now, now=self.now), "online")

    def test_automatic_presence_is_offline_when_inactive(self):
        self.assertEqual(resolve_presence_status(
            active=False, last_active_at=self.now, now=self.now), "offline")

    def test_active_session_goes_offline_after_heartbeat_timeout(self):
        stale = self.now - timedelta(seconds=91)
        self.assertEqual(resolve_presence_status(
            active=True, last_active_at=stale, now=self.now), "offline")

    def test_notifications_are_not_disabled_by_presence(self):
        for status in ("online", "offline", "idle", "dnd"):
            with self.subTest(status=status):
                self.assertTrue(notifications_enabled(status))

    def test_presence_migrations_limit_status_to_online_and_offline(self):
        migrations = Path(__file__).resolve().parents[1] / "migrations"
        binary = (migrations / "20261210_binary_automatic_presence.sql").read_text().lower()
        self.assertIn("check (presence_status in ('online', 'offline'))", binary)
        automatic = (migrations / "20261209_automatic_presence.sql").read_text().lower()
        self.assertIn("presence_manual", automatic)
        self.assertIn("presence_active", automatic)

    def test_mute_migration_creates_room_and_member_permission_storage(self):
        sql = (Path(__file__).resolve().parents[1] / "migrations" /
               "20261207_sub_room_mute_permissions.sql").read_text().lower()
        for value in ("can_mute_subrooms", "room_mute_default_permissions",
                      "room_role_mute_permissions", "sub_room_mutes",
                      "enable row level security"):
            self.assertIn(value, sql)

    def test_role_permission_migration_moves_mute_and_access_permissions_to_roles(self):
        sql = (Path(__file__).resolve().parents[1] / "migrations" /
               "20261208_role_permission_inheritance.sql").read_text().lower()
        for value in ("room_role_permissions", "can_send_messages", "can_read_history",
                      "can_manage_members", "can_manage_room_settings", "can_mute_subrooms",
                      "drop column if exists can_mute_subrooms",
                      "alter column can_mute_subrooms drop not null",
                      "coalesce(room_role_permissions.can_manage_members"):
            self.assertIn(value, sql)


if __name__ == "__main__":
    unittest.main()
