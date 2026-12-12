import unittest
from unittest.mock import patch

from cryptography.fernet import Fernet

from app.config import settings
from app.school_api import (
    _json_path,
    decrypt_api_credentials,
    encrypt_api_credentials,
    validate_api_base_url,
)


class SchoolRestApiTests(unittest.TestCase):
    def setUp(self):
        self.original_key = settings.school_integration_encryption_key
        settings.school_integration_encryption_key = Fernet.generate_key().decode("ascii")

    def tearDown(self):
        settings.school_integration_encryption_key = self.original_key

    @patch("app.school_api.socket.getaddrinfo")
    def test_public_https_base_url_is_accepted(self, resolver):
        resolver.return_value = [(None, None, None, None, ("93.184.216.34", 443))]
        self.assertEqual(
            validate_api_base_url("https://api.school.edu/v1/"),
            "https://api.school.edu/v1",
        )

    def test_non_https_and_embedded_credentials_are_rejected(self):
        for url in (
            "http://api.school.edu",
            "https://user:pass@api.school.edu",
            "https://api.school.edu:8443",
            "https://api.school.edu?token=secret",
        ):
            with self.subTest(url=url), self.assertRaises(ValueError):
                validate_api_base_url(url)

    @patch("app.school_api.socket.getaddrinfo")
    def test_private_dns_addresses_are_rejected(self, resolver):
        resolver.return_value = [(None, None, None, None, ("10.0.0.5", 443))]
        with self.assertRaisesRegex(ValueError, "Private, local"):
            validate_api_base_url("https://api.school.edu")

    def test_json_paths_support_nested_objects_and_arrays(self):
        value = {"data": {"items": [{"identity": {"id": "S-100"}}]}}
        self.assertEqual(_json_path(value, "data.items[0].identity.id"), "S-100")
        self.assertEqual(_json_path(value, "$.data.items[0].identity.id"), "S-100")
        self.assertEqual(_json_path(value, "data.missing"), None)

    def test_api_credentials_are_encrypted_and_round_trip(self):
        encrypted = encrypt_api_credentials("api_key", "secret-key-value", "X-School-Key")
        self.assertNotIn("secret-key-value", encrypted)
        self.assertEqual(
            decrypt_api_credentials(encrypted),
            {
                "auth_type": "api_key",
                "credential": "secret-key-value",
                "api_key_header": "X-School-Key",
            },
        )


if __name__ == "__main__":
    unittest.main()
