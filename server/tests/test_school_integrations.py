import unittest
from unittest.mock import patch

from app.school_integrations import _validate_public_host, _engine_url, IDENTIFIER_RE


class SchoolIntegrationRowFactoryTests(unittest.IsolatedAsyncioTestCase):
    async def test_setup_authorization_uses_positional_rows_with_dict_row_pool(self):
        from unittest.mock import AsyncMock, MagicMock
        from psycopg.rows import tuple_row
        from app.school_integrations import _authorized_setup

        cursor = MagicMock()
        cursor.execute = AsyncMock()
        cursor.fetchone = AsyncMock(return_value=(17, 23, "Demo School", "school@example.edu", "approved"))
        cursor_context = MagicMock()
        cursor_context.__aenter__ = AsyncMock(return_value=cursor)
        cursor_context.__aexit__ = AsyncMock(return_value=None)

        conn = MagicMock()
        conn.cursor = MagicMock(return_value=cursor_context)
        conn.execute = AsyncMock()

        result = await _authorized_setup(conn, "t" * 48)

        self.assertIs(conn.cursor.call_args.kwargs["row_factory"], tuple_row)
        self.assertEqual(result, (17, 23, "Demo School", "school@example.edu", "approved"))
        conn.execute.assert_awaited_once()

    async def test_setup_authorization_rejects_non_approved_application(self):
        from unittest.mock import AsyncMock, MagicMock
        from fastapi import HTTPException
        from app.school_integrations import _authorized_setup

        cursor = MagicMock()
        cursor.execute = AsyncMock()
        cursor.fetchone = AsyncMock(return_value=(17, 23, "Demo School", "school@example.edu", "pending"))
        cursor_context = MagicMock()
        cursor_context.__aenter__ = AsyncMock(return_value=cursor)
        cursor_context.__aexit__ = AsyncMock(return_value=None)

        conn = MagicMock()
        conn.cursor = MagicMock(return_value=cursor_context)
        conn.execute = AsyncMock()

        with self.assertRaises(HTTPException) as raised:
            await _authorized_setup(conn, "t" * 48)

        self.assertEqual(raised.exception.status_code, 401)
        conn.execute.assert_not_awaited()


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

    def test_postgres_connection_requires_encrypted_tls_without_ca(self):
        url, args = _engine_url("postgresql", "db.example.edu", 5432, "school", "readonly", "secret")
        self.assertEqual(url.query["sslmode"], "require")
        self.assertEqual(args["connect_timeout"], 8)

    def test_postgres_connection_verifies_tls_when_ca_is_provided(self):
        ca = "-----BEGIN CERTIFICATE-----\\nexample\\n-----END CERTIFICATE-----"
        url, _ = _engine_url("postgresql", "pooler.example.edu", 5432, "postgres", "reader.project", "secret", ca)
        self.assertEqual(url.query["sslmode"], "verify-full")
        self.assertEqual(url.query["sslrootcert"], ca)

    def test_supabase_authentication_error_is_actionable(self):
        from app.school_integrations import _connection_failure
        code, message = _connection_failure(Exception("password authentication failed"))
        self.assertEqual(code, "authentication_failed")
        self.assertIn("role-name.project-ref", message)



class SchoolIntegrationCredentialTests(unittest.TestCase):
    def setUp(self):
        from cryptography.fernet import Fernet
        from app.config import settings

        self.settings = settings
        self.original_key = settings.school_integration_encryption_key
        settings.school_integration_encryption_key = Fernet.generate_key().decode("ascii")

    def tearDown(self):
        self.settings.school_integration_encryption_key = self.original_key

    def test_decrypt_credentials_uses_newline_separator(self):
        from app.school_integrations import _decrypt_credentials, _fernet

        password = "secret-with-a-newline\ninside"
        encrypted = _fernet().encrypt(
            f"school_reader\n{password}".encode("utf-8")
        ).decode("ascii")

        self.assertEqual(
            _decrypt_credentials(encrypted),
            ("school_reader", password),
        )

    def test_decrypt_credentials_rejects_invalid_ciphertext(self):
        from fastapi import HTTPException
        from app.school_integrations import _decrypt_credentials

        with self.assertRaises(HTTPException) as raised:
            _decrypt_credentials("not-a-fernet-token")

        self.assertEqual(raised.exception.status_code, 503)

    def test_decrypt_credentials_rejects_payload_without_separator(self):
        from fastapi import HTTPException
        from app.school_integrations import _decrypt_credentials, _fernet

        encrypted = _fernet().encrypt(
            b"school_reader_without_password_separator"
        ).decode("ascii")

        with self.assertRaises(HTTPException) as raised:
            _decrypt_credentials(encrypted)

        self.assertEqual(raised.exception.status_code, 503)


class SchoolIntegrationReadOnlyTests(unittest.TestCase):
    def test_postgres_read_only_role_is_accepted(self):
        from unittest.mock import Mock
        from app.school_integrations import _validate_postgres_read_only_role

        conn = Mock()
        role_result = Mock()
        role_result.one.return_value = (
            False, False, False, False, False, True, True, False
        )
        grants_result = Mock()
        grants_result.one.return_value = (False, False, False, False)
        conn.execute.side_effect = [role_result, grants_result]
        _validate_postgres_read_only_role(conn)

    def test_postgres_role_with_write_grants_is_rejected(self):
        from unittest.mock import Mock
        from app.school_integrations import _validate_postgres_read_only_role

        conn = Mock()
        role_result = Mock()
        role_result.one.return_value = (
            False, False, False, False, False, True, True, False
        )
        grants_result = Mock()
        grants_result.one.return_value = (True, False, False, False)
        conn.execute.side_effect = [role_result, grants_result]
        with self.assertRaisesRegex(ValueError, "INSERT/UPDATE/DELETE/TRUNCATE"):
            _validate_postgres_read_only_role(conn)

    def test_postgres_elevated_or_writable_role_is_rejected(self):
        from unittest.mock import Mock
        from app.school_integrations import _validate_postgres_read_only_role

        for row in (
            (True, False, False, False, False, True, True, False),
            (False, False, False, False, False, False, True, False),
            (False, False, False, False, False, True, True, True),
        ):
            with self.subTest(row=row):
                conn = Mock()
                role_result = Mock()
                role_result.one.return_value = row
                grants_result = Mock()
                grants_result.one.return_value = (False, False, False, False)
                conn.execute.side_effect = [role_result, grants_result]
                with self.assertRaises(ValueError):
                    _validate_postgres_read_only_role(conn)


    def test_postgres_schema_create_privilege_is_reported_separately(self):
        from unittest.mock import Mock
        from app.school_integrations import _validate_postgres_read_only_role

        conn = Mock()
        role_result = Mock()
        role_result.one.return_value = (False, False, False, False, False, True, True, False)
        grants_result = Mock()
        grants_result.one.return_value = (False, False, True, False)
        conn.execute.side_effect = [role_result, grants_result]
        with self.assertRaisesRegex(ValueError, "CREATE on a schema"):
            _validate_postgres_read_only_role(conn)

    def test_postgres_write_privilege_scan_skips_schemas_without_usage(self):
        from unittest.mock import Mock
        from app.school_integrations import _validate_postgres_read_only_role

        conn = Mock()
        role_result = Mock()
        role_result.one.return_value = (False, False, False, False, False, True, True, False)
        grants_result = Mock()
        grants_result.one.return_value = (False, False, False, False)
        conn.execute.side_effect = [role_result, grants_result]

        _validate_postgres_read_only_role(conn)
        privilege_query = str(conn.execute.call_args_list[1].args[0])
        self.assertIn("case when has_schema_privilege", privilege_query.lower())
        self.assertIn("else false end", privilege_query.lower())

    def test_postgres_sequence_usage_is_not_mistaken_for_write_access(self):
        from unittest.mock import Mock
        from app.school_integrations import _validate_postgres_read_only_role

        conn = Mock()
        role_result = Mock()
        role_result.one.return_value = (False, False, False, False, False, True, True, False)
        grants_result = Mock()
        grants_result.one.return_value = (False, False, False, False)
        conn.execute.side_effect = [role_result, grants_result]
        _validate_postgres_read_only_role(conn)


class SchoolIntegrationMappingTests(unittest.TestCase):
    def _mapping(self):
        return {
            "students": {
                "identifier_label": "Student ID",
                "identifier_placeholder": "Enter your student ID",
                "table": "ethiconsortia_demo_students",
                "id_column": "student_no",
                "name_column": "full_name",
                "status_column": "enrollment_status",
                "eligible_value": "enrolled",
            },
            "employees": {
                "identifier_label": "Employee number",
                "identifier_placeholder": "Enter your employee number",
                "table": "ethiconsortia_demo_staff",
                "id_column": "employee_no",
                "name_column": "full_name",
                "role_column": "role",
                "active_column": "is_active",
                "active_value": "true",
                "access_code_table": "ethiconsortia_demo_staff_codes",
                "access_code_employee_id_column": "staff_id",
                "access_code_staff_id_column": "staff_id",
                "access_code_column": "code_hash",
                "access_code_expires_at_column": "expires_at",
                "access_code_used_at_column": "used_at",
                "access_code_is_hashed": True,
            },
        }

    def test_mapping_accepts_separate_employee_access_code_table(self):
        from app.school_integrations import MappingIn

        result = MappingIn.model_validate({
            "token": "x" * 48,
            "mapping": self._mapping(),
        })
        self.assertEqual(
            result.mapping["employees"]["access_code_table"],
            "ethiconsortia_demo_staff_codes",
        )

    def test_mapping_rejects_missing_school_specific_identifier_label(self):
        from pydantic import ValidationError
        from app.school_integrations import MappingIn

        mapping = self._mapping()
        mapping["students"]["identifier_label"] = ""
        with self.assertRaises(ValidationError):
            MappingIn.model_validate({"token": "x" * 48, "mapping": mapping})

    def test_mapping_rejects_join_without_employee_reference_column(self):
        from pydantic import ValidationError
        from app.school_integrations import MappingIn

        mapping = self._mapping()
        mapping["employees"].pop("access_code_staff_id_column")
        with self.assertRaises(ValidationError):
            MappingIn.model_validate({"token": "x" * 48, "mapping": mapping})

    def test_mapping_rejects_sql_injection_in_code_table_name(self):
        from pydantic import ValidationError
        from app.school_integrations import MappingIn

        mapping = self._mapping()
        mapping["employees"]["access_code_table"] = "staff_codes; DROP TABLE users"
        with self.assertRaises(ValidationError):
            MappingIn.model_validate({"token": "x" * 48, "mapping": mapping})


if __name__ == "__main__":
    unittest.main()
