from pathlib import Path
import unittest
from datetime import datetime, timedelta, timezone

from app.presence import notifications_enabled, resolve_presence_status


class PresenceTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 7, 12, 0, tzinfo=timezone.utc)

    def test_automatic_presence_is_online_while_app_is_active(self):
        self.assertEqual(resolve_presence_status(
            "online", None, manual=False, active=True, now=self.now), "online")

    def test_automatic_presence_is_offline_when_app_is_inactive(self):
        self.assertEqual(resolve_presence_status(
            "online", None, manual=False, active=False, now=self.now), "offline")

    def test_manual_statuses_override_automatic_presence(self):
        for status in ("online", "idle", "dnd", "offline"):
            with self.subTest(status=status):
                self.assertEqual(resolve_presence_status(
                    status, None, manual=True, active=False, now=self.now), status)

    def test_expired_manual_status_returns_to_automatic_presence(self):
        expired = self.now - timedelta(seconds=1)
        self.assertEqual(resolve_presence_status(
            "dnd", expired, manual=True, active=True, now=self.now), "online")
        self.assertEqual(resolve_presence_status(
            "dnd", expired, manual=True, active=False, now=self.now), "offline")

    def test_manual_status_remains_until_expiry(self):
        future = self.now + timedelta(hours=1)
        for status in ("idle", "dnd", "offline"):
            with self.subTest(status=status):
                self.assertEqual(resolve_presence_status(
                    status, future, manual=True, active=True, now=self.now), status)
                self.assertEqual(resolve_presence_status(
                    status, future, manual=True, active=False, now=self.now), status)

    def test_only_dnd_disables_notifications(self):
        self.assertFalse(notifications_enabled("dnd"))
        for status in ("online", "idle", "offline"):
            self.assertTrue(notifications_enabled(status))

    def test_migration_contains_read_cursors_and_presence(self):
        sql = (Path(__file__).resolve().parents[1] / "migrations" /
               "20261207_presence_room_unread.sql").read_text().lower()
        for value in ("room_read_cursors", "enable row level security",
                      "seed_room_read_cursors_for_member", "can_manage_room_settings",
                      "presence_expires_at"):
            self.assertIn(value, sql)
        automatic = (Path(__file__).resolve().parents[1] / "migrations" /
                     "20261209_automatic_presence.sql").read_text().lower()
        self.assertIn("presence_manual", automatic)
        self.assertIn("presence_active", automatic)


if __name__ == "__main__":
    unittest.main()
