import unittest
from unittest.mock import AsyncMock

from app.codes import hash_code
from app.schools import (
    CodeRejected,
    _FIND_CODE,
    _FIND_STUDENT,
    _consume_staff_code,
    _normalize_demo_staff_role,
)


class DemoSchoolSchemaTests(unittest.TestCase):
    def test_demo_identity_queries_use_prefixed_tables(self):
        self.assertIn("public.ethiconsortia_demo_staff_codes", _FIND_CODE)
        self.assertIn("public.ethiconsortia_demo_staff", _FIND_CODE)
        self.assertIn("public.ethiconsortia_demo_students", _FIND_STUDENT)
        self.assertNotIn("from staff_codes", _FIND_CODE.lower())
        self.assertNotIn("join staff ", _FIND_CODE.lower())
        self.assertNotIn("from students ", _FIND_STUDENT.lower())
        self.assertNotIn("for update", _FIND_CODE.lower())

    def test_demo_staff_roles_are_normalized(self):
        self.assertEqual(_normalize_demo_staff_role("Professor"), "professor")
        self.assertEqual(_normalize_demo_staff_role("ADMIN"), "admin")
        self.assertEqual(_normalize_demo_staff_role("Administrator"), "admin")
        self.assertEqual(_normalize_demo_staff_role("Supervisor"), "supervisor")


class DemoSchoolCodeRedemptionTests(unittest.IsolatedAsyncioTestCase):
    async def test_code_redemption_is_recorded_in_application_database(self):
        cursor = AsyncMock()
        cursor.fetchone.return_value = (1,)
        app_conn = AsyncMock()
        app_conn.execute.return_value = cursor

        await _consume_staff_code(app_conn, 1, "DEMO-STAFF-PROF-2026")

        query, params = app_conn.execute.await_args.args
        self.assertIn("school_staff_code_redemptions", query)
        self.assertIn("on conflict do nothing", query.lower())
        self.assertEqual(params, (1, hash_code("DEMO-STAFF-PROF-2026")))

    async def test_already_redeemed_code_is_rejected(self):
        cursor = AsyncMock()
        cursor.fetchone.return_value = None
        app_conn = AsyncMock()
        app_conn.execute.return_value = cursor

        with self.assertRaises(CodeRejected):
            await _consume_staff_code(app_conn, 1, "DEMO-STAFF-PROF-2026")


if __name__ == "__main__":
    unittest.main()
