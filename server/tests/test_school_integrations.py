import unittest
from unittest.mock import patch

from app.school_integrations import _validate_public_host, _engine_url, IDENTIFIER_RE


class SchoolIntegrationValidationTests(unittest.TestCase):
    def test_private_and_local_hosts_are_rejected(self):
        for host in ("localhost", "127.0.0.1", "10.0.0.4", "192.168.1.10", "::1"):
            with self.subTest(host=host), self.assertRaises(ValueError):
                _validate_public_host(host)

    @patch("app.school_integrations.socket.getaddrinfo")
    def test_hostname_resolving_to_private_address_is_rejected(self, resolver):
        resolver.return_value = [(None, None, None, None, ("172.16.0.8", 0))]
        with self.assertRaises(ValueError):
            _validate_public_host("school-db.example.edu")

    def test_identifier_validation_rejects_sql_fragments(self):
        self.assertTrue(IDENTIFIER_RE.fullmatch("student_records"))
        self.assertFalse(IDENTIFIER_RE.fullmatch("student_records; DROP TABLE users"))
        self.assertFalse(IDENTIFIER_RE.fullmatch("public.users where 1=1"))

    def test_postgres_connection_url_requires_verified_tls(self):
        url, args = _engine_url("postgresql", "db.example.edu", 5432, "school", "readonly", "secret")
        self.assertEqual(url.query["sslmode"], "verify-full")
        self.assertEqual(args["connect_timeout"], 8)


if __name__ == "__main__":
    unittest.main()
