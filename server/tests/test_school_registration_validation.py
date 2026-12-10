import unittest

from app.school_onboarding import DATABASE_TYPES, EMAIL_RE


class SchoolRegistrationValidationTests(unittest.TestCase):
    def test_database_catalog_includes_all_four_platform_categories(self):
        expected = {"PostgreSQL", "MariaDB", "MongoDB", "Amazon DynamoDB", "Snowflake", "Google BigQuery", "Neo4j", "ClickHouse"}
        self.assertTrue(expected.issubset(DATABASE_TYPES))
        self.assertIn("Not sure yet", DATABASE_TYPES)

    def test_school_contact_addresses_with_s_are_accepted(self):
        self.assertIsNotNone(EMAIL_RE.fullmatch("it.support@schools.edu"))

    def test_email_whitespace_is_rejected(self):
        for address in ("person name@example.edu", "person@exa mple.edu"):
            with self.subTest(address=address):
                self.assertIsNone(EMAIL_RE.fullmatch(address))

    def test_email_without_domain_suffix_is_rejected(self):
        self.assertIsNone(EMAIL_RE.fullmatch("person@example"))


if __name__ == "__main__":
    unittest.main()
