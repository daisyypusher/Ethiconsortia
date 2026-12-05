import os
import unittest

os.environ.setdefault("DATABASE_URL", "postgresql://test:test@localhost/test")

from app.alerts import _FROM


class LegacyAlertScopeTests(unittest.TestCase):
    def test_admin_scope_includes_assigned_departments(self):
        self.assertIn(
            "r.department_id in (select department_id from admin_departments",
            _FROM.lower(),
        )

    def test_admin_scope_includes_departments_of_joined_rooms(self):
        self.assertIn("join room_members rm2", _FROM.lower())
        self.assertIn("r2.department_id is not null", _FROM.lower())

    def test_every_role_can_see_rooms_they_host(self):
        self.assertIn("r.host_id = %(me)s", _FROM.lower())

    def test_professors_can_see_rooms_they_join(self):
        self.assertIn("%(professor)s", _FROM.lower())
        self.assertIn("where rm.room_id = r.room_id and rm.user_id = %(me)s", _FROM.lower())

    def test_alert_feed_is_room_based_not_web_dm_based(self):
        self.assertIn("join sub_rooms s", _FROM.lower())
        self.assertNotIn("dm_threads", _FROM.lower())

    def test_shared_alert_scope_has_balanced_parentheses(self):
        self.assertEqual(_FROM.count("("), _FROM.count(")"))


if __name__ == "__main__":
    unittest.main()
