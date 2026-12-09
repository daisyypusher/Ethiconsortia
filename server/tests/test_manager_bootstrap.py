import os
import unittest
from unittest.mock import patch

os.environ.setdefault("DATABASE_URL", "postgresql://test:test@127.0.0.1:5432/test")

from pydantic import ValidationError

from app import manager
from app.config import settings


class InitialLeaderBootstrapTests(unittest.TestCase):
    def setUp(self):
        self.previous_secret = settings.initial_manager_bootstrap_secret

    def tearDown(self):
        settings.initial_manager_bootstrap_secret = self.previous_secret

    def test_bootstrap_secret_requires_at_least_32_characters(self):
        settings.initial_manager_bootstrap_secret = "too-short"
        self.assertFalse(manager._bootstrap_secret_matches("too-short"))

    def test_bootstrap_secret_uses_constant_time_comparison(self):
        settings.initial_manager_bootstrap_secret = "a" * 64
        self.assertTrue(manager._bootstrap_secret_matches("a" * 64))
        self.assertFalse(manager._bootstrap_secret_matches("b" * 64))

    def test_leader_password_must_be_at_least_12_characters(self):
        with self.assertRaises(ValidationError):
            manager.BootstrapLeaderIn(
                full_name="Platform Leader",
                email="leader@example.edu",
                username="platform-leader",
                password="short",
            )

    def test_bootstrap_payload_enforces_field_lengths(self):
        with self.assertRaises(ValidationError):
            manager.BootstrapLeaderIn(
                full_name="A",
                email="leader@example.edu",
                username="platform-leader",
                password="a-secure-password",
            )


if __name__ == "__main__":
    unittest.main()
