import os
import unittest

os.environ.setdefault("DATABASE_URL", "postgresql://test:test@127.0.0.1:5432/test")
os.environ.setdefault("CORS_ORIGINS", "https://ethiconsortia.vercel.app")
os.environ.setdefault("API_PROXY_SECRET", "test-proxy-secret")

from pydantic import ValidationError

from app import auth
from app.main import SecurityMiddleware


class FakeCursor:
    def __init__(self, connection):
        self.connection = connection
        self.bucket = None

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False

    async def execute(self, query, params=()):
        if "returning attempts" in query:
            self.bucket = params[0]
            self.connection.attempts[self.bucket] = self.connection.attempts.get(self.bucket, 0) + 1

    async def fetchone(self):
        return (self.connection.attempts[self.bucket],)


class FakeConnection:
    def __init__(self):
        self.attempts = {}

    def cursor(self, row_factory=None):
        return FakeCursor(self)


class LoginSecurityTests(unittest.IsolatedAsyncioTestCase):
    def test_login_payload_has_strict_length_bounds(self):
        with self.assertRaises(ValidationError):
            auth.LoginIn(username="u" * 51, password="valid-password")
        with self.assertRaises(ValidationError):
            auth.LoginIn(username="student", password="p" * 129)

    def test_password_verification_is_case_sensitive(self):
        password_hash = auth.ph.hash("CorrectHorseBatteryStaple")
        self.assertTrue(auth.ph.verify(password_hash, "CorrectHorseBatteryStaple"))
        with self.assertRaises(auth.VerificationError):
            auth.ph.verify(password_hash, "correcthorsebatterystaple")

    def test_rate_limit_bucket_is_a_non_reversible_username_digest(self):
        bucket = auth._login_bucket("Student")
        self.assertEqual(len(bucket), 64)
        self.assertNotEqual(bucket, "login:student")
        self.assertEqual(bucket, auth._login_bucket(" student "))
        # Rate limiting deliberately groups case variants to prevent bypasses;
        # this does not change case-sensitive account lookup.
        self.assertEqual(bucket, auth._login_bucket("student"))
        self.assertNotEqual(bucket, auth._login_bucket("another-student"))

    async def test_login_attempts_are_throttled_without_account_lookup(self):
        conn = FakeConnection()
        for _ in range(auth.LOGIN_ATTEMPT_LIMIT):
            self.assertFalse(await auth._consume_login_attempt(conn, "student"))
        self.assertTrue(await auth._consume_login_attempt(conn, "student"))


class SecurityMiddlewareTests(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # Other test modules may import app.config before this module sets
        # environment defaults, so configure the already-loaded settings too.
        from app.config import settings
        settings.api_proxy_secret = "test-proxy-secret"

    def test_api_schema_and_interactive_docs_are_disabled(self):
        from app.main import app
        self.assertIsNone(app.docs_url)
        self.assertIsNone(app.redoc_url)
        self.assertIsNone(app.openapi_url)

    async def _run(self, path, body=b"", content_length=None, origin="https://ethiconsortia.vercel.app", method="POST", proxy_token="test-proxy-secret"):
        sent = []
        headers = []
        if origin is not None:
            headers.append((b"origin", origin.encode()))
        if proxy_token is not None:
            headers.append((b"x-ethiconsortia-proxy-token", proxy_token.encode()))
        if content_length is not None:
            headers.append((b"content-length", str(content_length).encode()))
        scope = {
            "type": "http",
            "asgi": {"version": "3.0"},
            "http_version": "1.1",
            "method": method,
            "scheme": "https",
            "path": path,
            "raw_path": path.encode(),
            "query_string": b"",
            "headers": headers,
            "server": ("test", 443),
            "client": ("127.0.0.1", 12345),
        }

        async def receive():
            return {"type": "http.request", "body": body, "more_body": False}

        async def send(message):
            sent.append(message)

        async def app(scope, receive, send):
            await receive()
            await send({"type": "http.response.start", "status": 200, "headers": []})
            await send({"type": "http.response.body", "body": b"ok"})

        await SecurityMiddleware(app)(scope, receive, send)
        return sent

    async def test_api_responses_receive_security_and_no_store_headers(self):
        sent = await self._run("/api/profile")
        headers = dict(sent[0]["headers"])
        self.assertEqual(headers[b"x-content-type-options"], b"nosniff")
        self.assertEqual(headers[b"x-frame-options"], b"DENY")
        self.assertEqual(headers[b"cache-control"], b"no-store")
        self.assertEqual(headers[b"referrer-policy"], b"strict-origin-when-cross-origin")

    async def test_api_requests_require_the_trusted_gateway_secret(self):
        missing = await self._run("/api/profile", proxy_token=None)
        invalid = await self._run("/api/profile", proxy_token="not-the-secret")
        self.assertEqual(missing[0]["status"], 403)
        self.assertEqual(invalid[0]["status"], 403)

    async def test_render_static_origin_requires_the_trusted_gateway_secret(self):
        sent = await self._run("/", method="GET", proxy_token=None)
        self.assertEqual(sent[0]["status"], 403)

    async def test_render_health_check_remains_public(self):
        sent = await self._run("/health", method="GET", proxy_token=None)
        self.assertEqual(sent[0]["status"], 200)

    async def test_state_changing_api_requests_reject_untrusted_origins(self):
        sent = await self._run("/api/profile", origin="https://evil.vercel.app")
        self.assertEqual(sent[0]["status"], 403)

    async def test_state_changing_api_requests_require_an_origin(self):
        sent = await self._run("/api/profile", origin=None)
        self.assertEqual(sent[0]["status"], 403)

    async def test_oversized_api_body_is_rejected(self):
        sent = await self._run("/api/test", body=b"x" * (1024 * 1024 + 1))
        self.assertEqual(sent[0]["status"], 413)


if __name__ == "__main__":
    unittest.main()
