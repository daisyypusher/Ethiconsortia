import io
import unittest
from urllib.error import HTTPError
from unittest.mock import MagicMock, Mock, patch

from cryptography.fernet import Fernet

from app.config import settings
from app.school_integrations import MappingIn
from app.schools import _is_eligible_student_status
from pydantic import ValidationError

from app.school_api import (
    _json_path,
    _request_json,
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

    def test_school_json_response_mapping_accepts_nested_paths(self):
        mapping = {
            "adapter": "rest_json",
            "students": {
                "identifier_label": "Student number",
                "identifier_placeholder": "Enter your student number",
                "record_path": "$.data.students[0]",
                "id_path": "identity.studentNo",
                "full_name_path": "profile.fullName",
                "status_path": "enrollment.status",
                "eligible_value": "enrolled",
            },
            "employees": {
                "identifier_label": "Employee number",
                "identifier_placeholder": "Enter your employee number",
                "record_path": "data.employee",
                "id_path": "employeeNo",
                "full_name_path": "fullName",
                "role_path": "job.role",
                "active_path": "active",
                "active_value": "true",
            },
        }
        validated = MappingIn.model_validate({"token": "t" * 48, "mapping": mapping})
        self.assertEqual(validated.mapping["students"]["record_path"], "$.data.students[0]")

    def test_school_json_response_mapping_rejects_invalid_paths(self):
        mapping = {
            "adapter": "rest_json",
            "students": {
                "identifier_label": "Student number",
                "identifier_placeholder": "Enter your student number",
                "record_path": "data..students",
                "id_path": "id",
                "full_name_path": "name",
                "status_path": "status",
                "eligible_value": "enrolled",
            },
            "employees": {
                "identifier_label": "Employee number",
                "identifier_placeholder": "Enter your employee number",
                "id_path": "id",
                "full_name_path": "name",
                "role_path": "role",
                "active_path": "active",
                "active_value": "true",
            },
        }
        with self.assertRaises(ValidationError):
            MappingIn.model_validate({"token": "t" * 48, "mapping": mapping})

    @patch("app.school_api.validate_api_base_url", return_value="https://api.school.edu")
    @patch("app.school_api.urllib.request.build_opener")
    def test_json_404_is_a_valid_no_match_response(self, build_opener, _validate_url):
        opener = Mock()
        opener.open.side_effect = HTTPError(
            "https://api.school.edu/students/verify",
            404,
            "Not Found",
            {"Content-Type": "application/json"},
            io.BytesIO(b'{"data":null}'),
        )
        build_opener.return_value = opener
        result = _request_json(
            "https://api.school.edu", "/students/verify", "POST", "identifier",
            "missing-student", {"auth_type": "bearer", "credential": "token"},
            allow_not_found=True,
        )
        self.assertEqual(result, {"data": None})

    def test_api_credentials_are_encrypted_and_round_trip(self):
        encrypted = encrypt_api_credentials("api_key", "secret-key-value", "X-School-Key")
        self.assertNotIn("secret-key-value", encrypted)
        self.assertEqual(
            decrypt_api_credentials(encrypted),
            {
                "auth_type": "api_key",
                "credential": "secret-key-value",
                "api_key_header": "X-School-Key",
                "project_api_key": "",
            },
        )

    def test_supabase_project_api_key_is_encrypted_and_round_trips_separately(self):
        encrypted = encrypt_api_credentials(
            "bearer", "function-bearer-token", "X-API-Key", "sb_publishable_project-key"
        )
        self.assertNotIn("function-bearer-token", encrypted)
        self.assertNotIn("sb_publishable_project-key", encrypted)
        self.assertEqual(
            decrypt_api_credentials(encrypted),
            {
                "auth_type": "bearer",
                "credential": "function-bearer-token",
                "api_key_header": "X-API-Key",
                "project_api_key": "sb_publishable_project-key",
            },
        )

    def test_legacy_encrypted_api_credentials_remain_compatible(self):
        legacy_payload = (
            b'rest-json-v1:{"auth_type":"bearer","credential":"legacy-token",'
            b'"api_key_header":"X-API-Key"}'
        )
        encrypted = Fernet(settings.school_integration_encryption_key.encode("ascii")).encrypt(legacy_payload).decode("ascii")
        self.assertEqual(decrypt_api_credentials(encrypted)["project_api_key"], "")

    @patch("app.school_api.validate_api_base_url", return_value="https://demo.supabase.co")
    @patch("app.school_api.urllib.request.build_opener")
    def test_supabase_apikey_and_custom_bearer_are_sent_in_separate_headers(self, build_opener, _validate_url):
        response = MagicMock()
        response.__enter__.return_value = response
        response.status = 200
        response.headers = {"Content-Type": "application/json"}
        response.read.return_value = b"{}"
        opener = MagicMock()
        opener.open.return_value = response
        build_opener.return_value = opener

        _request_json(
            "https://demo.supabase.co", "/functions/v1/verify", "POST", "identifier",
            "S-100",
            {
                "auth_type": "bearer",
                "credential": "private-function-token",
                "api_key_header": "X-API-Key",
                "project_api_key": "sb_publishable_project-key",
            },
        )

        request = opener.open.call_args.args[0]
        self.assertEqual(request.get_header("Apikey"), "sb_publishable_project-key")
        self.assertEqual(request.get_header("Authorization"), "Bearer private-function-token")


class StudentEligibilityStatusTests(unittest.TestCase):
    def test_active_and_enrolled_are_both_eligible(self):
        mapping = {"eligible_value": "active, enrolled"}
        self.assertTrue(_is_eligible_student_status("active", mapping))
        self.assertTrue(_is_eligible_student_status("enrolled", mapping))

    def test_eligibility_is_case_insensitive_and_trims_whitespace(self):
        mapping = {"eligible_value": " active , ENROLLED "}
        self.assertTrue(_is_eligible_student_status(" Active ", mapping))
        self.assertTrue(_is_eligible_student_status("ENROLLED", mapping))

    def test_inactive_or_unconfigured_status_is_rejected(self):
        mapping = {"eligible_value": "active, enrolled"}
        self.assertFalse(_is_eligible_student_status("inactive", mapping))
        self.assertFalse(_is_eligible_student_status(None, mapping))

    def test_legacy_single_status_mapping_remains_supported(self):
        self.assertTrue(_is_eligible_student_status("enrolled", {"eligible_value": "enrolled"}))
        self.assertFalse(_is_eligible_student_status("active", {"eligible_value": "enrolled"}))


if __name__ == "__main__":
    unittest.main()
