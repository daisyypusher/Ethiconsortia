import unittest

from pydantic import ValidationError

from app.school_onboarding import DATABASE_TYPES, EMAIL_RE, SchoolRegistrationIn


class SchoolRegistrationValidationTests(unittest.TestCase):
    def test_database_catalog_includes_all_four_platform_categories(self):
        expected = {"PostgreSQL", "MariaDB", "MongoDB", "Amazon DynamoDB", "Snowflake", "Google BigQuery", "Neo4j", "ClickHouse"}
        self.assertTrue(expected.issubset(DATABASE_TYPES))
        self.assertIn("Not sure yet", DATABASE_TYPES)


    def test_other_institution_type_requires_a_specific_value(self):
        base = {
            "school_name": "Example Institute",
            "school_type": "Other",
            "country": "Philippines",
            "city": "Caloocan",
            "contact_name": "Alex Morgan",
            "contact_role": "IT Director",
            "contact_email": "alex@example.edu",
            "database_type": "PostgreSQL",
            "authorized": True,
        }
        with self.assertRaises(ValidationError):
            SchoolRegistrationIn(**base)
        request = SchoolRegistrationIn(**base, school_type_other="Research institute")
        self.assertEqual(request.school_type_other, "Research institute")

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
