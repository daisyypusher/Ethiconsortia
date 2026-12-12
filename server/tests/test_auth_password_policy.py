import unittest

from app.auth import password_policy_errors


class RegistrationPasswordPolicyTests(unittest.TestCase):
    def test_accepts_password_meeting_every_requirement(self):
        self.assertEqual(password_policy_errors("Campus2026!"), [])

    def test_reports_each_missing_requirement(self):
        self.assertEqual(
            password_policy_errors("password"),
            ["one uppercase letter", "one number", "one symbol"],
        )

    def test_accepts_unicode_symbol(self):
        self.assertEqual(password_policy_errors("Campus2026💙"), [])


if __name__ == "__main__":
    unittest.main()
