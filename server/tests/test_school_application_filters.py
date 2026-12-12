import unittest

from fastapi import HTTPException

from app.manager import (
    _build_school_application_list_query,
    _build_deleted_school_application_list_query,
    _leader,
    _normalize_school_application_status,
)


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

    def test_only_leader_manager_can_soft_delete_restore_and_permanently_delete(self):
        leader = {"manager_role": "leader"}
        backup = {"manager_role": "backup"}
        self.assertIs(_leader(leader), leader)
        with self.assertRaises(HTTPException) as raised:
            _leader(backup)
        self.assertEqual(raised.exception.status_code, 403)


    def test_deleted_application_query_only_returns_deleted_records_and_includes_deleter(self):
        query, params = _build_deleted_school_application_list_query("Biringan", 25, 5)
        self.assertIn("r.deleted_at is not null", query.lower())
        self.assertIn("left join platform_managers", query.lower())
        self.assertIn("m.full_name", query.lower())
        self.assertIn("r.school_name ilike %s", query.lower())
        self.assertEqual(params, ("%Biringan%", "%Biringan%", "%Biringan%", "%Biringan%", 25, 5))

    def test_all_statuses_and_empty_search_omit_optional_filters(self):
        query, params = _build_school_application_list_query(None, "", 100, 0)
        self.assertIn("where deleted_at is null", query.lower())
        self.assertNotIn("status = %s", query.lower())
        self.assertEqual(params, (100, 0))

    def test_status_filter_adds_only_status_predicate(self):
        query, params = _build_school_application_list_query("pending", "", 50, 10)
        self.assertIn("where deleted_at is null and status = %s", query.lower())
        self.assertEqual(params, ("pending", 50, 10))

    def test_search_filter_adds_four_bound_patterns_including_custom_school_type(self):
        query, params = _build_school_application_list_query(None, "Biringan", 100, 0)
        self.assertIn("school_name ilike %s", query.lower())
        self.assertIn("school_type_other ilike %s", query.lower())
        self.assertIn("contact_email ilike %s", query.lower())
        self.assertIn("city ilike %s", query.lower())
        self.assertEqual(params, ("%Biringan%", "%Biringan%", "%Biringan%", "%Biringan%", 100, 0))

    def test_status_and_search_filters_compose(self):
        query, params = _build_school_application_list_query("pending", "Biringan", 25, 5)
        self.assertIn("where deleted_at is null and status = %s and (school_name ilike %s", query.lower())
        self.assertEqual(
            params,
            ("pending", "%Biringan%", "%Biringan%", "%Biringan%", "%Biringan%", 25, 5),
        )



if __name__ == "__main__":
    unittest.main()
