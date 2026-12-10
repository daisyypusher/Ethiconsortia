import unittest

from fastapi import HTTPException

from app.manager import _normalize_school_application_status


class SchoolApplicationStatusFilterTests(unittest.TestCase):
    def test_missing_status_means_all_statuses(self):
        self.assertIsNone(_normalize_school_application_status(None))

    def test_empty_or_whitespace_status_means_all_statuses(self):
        self.assertIsNone(_normalize_school_application_status(""))
        self.assertIsNone(_normalize_school_application_status("   "))

    def test_valid_status_is_normalized(self):
        self.assertEqual(_normalize_school_application_status(" PENDING "), "pending")
        self.assertEqual(_normalize_school_application_status("Approved"), "approved")

    def test_unknown_status_is_rejected(self):
        with self.assertRaises(HTTPException) as raised:
            _normalize_school_application_status("archived")
        self.assertEqual(raised.exception.status_code, 400)


if __name__ == "__main__":
    unittest.main()
