import unittest

from app.school_onboarding import EMAIL_RE


class SchoolRegistrationValidationTests(unittest.TestCase):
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
