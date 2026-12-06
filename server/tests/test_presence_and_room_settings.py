from pathlib import Path
import unittest
from datetime import datetime, timedelta, timezone

from app.presence import notifications_enabled, resolve_presence_status


class PresenceTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 7, 12, 0, tzinfo=timezone.utc)

    def test_expired_status_reverts_to_online(self):
        self.assertEqual(resolve_presence_status("dnd", self.now - timedelta(seconds=1),
                         self.now - timedelta(hours=1), self.now), "online")

    def test_automatic_idle_after_ten_minutes(self):
        self.assertEqual(resolve_presence_status("online", None,
                         self.now - timedelta(minutes=10), self.now), "idle")

    def test_recent_activity_remains_online(self):
        self.assertEqual(resolve_presence_status("online", None,
                         self.now - timedelta(minutes=9), self.now), "online")

    def test_manual_idle_dnd_offline_until_expiry(self):
        for status in ("idle", "dnd", "offline"):
            with self.subTest(status=status):
                self.assertEqual(resolve_presence_status(status,
                    self.now + timedelta(hours=1), self.now, self.now), status)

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


if __name__ == "__main__":
    unittest.main()
