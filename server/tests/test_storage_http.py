import unittest
from unittest.mock import patch

from app import storage_http


class _Response:
    status = 201

    def __init__(self, body=b'{"ok":true}'):
        self.body = body
        self.closed = False

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.closed = True

    def read(self, limit):
        return self.body[:limit]


class _Opener:
    def __init__(self, response):
        self.response = response
        self.request = None
        self.timeout = None

    def open(self, request, timeout):
        self.request = request
        self.timeout = timeout
        return self.response


class StorageHTTPTests(unittest.TestCase):
    def test_request_sets_identity_encoding_and_timeout(self):
        response = _Response()
        opener = _Opener(response)
        with patch.object(storage_http, "build_opener", return_value=opener):
            result = storage_http._request_sync(
                "POST",
                "https://storage.example.test/object",
                {"Authorization": "Bearer test"},
                b"payload",
                None,
                12,
            )

        self.assertEqual(result.status_code, 201)
        self.assertEqual(result.json(), {"ok": True})
        self.assertEqual(opener.request.get_header("Accept-encoding"), "identity")
        self.assertEqual(opener.request.get_header("Authorization"), "Bearer test")
        self.assertEqual(opener.timeout, 12)
        self.assertTrue(response.closed)

    def test_redirect_handler_never_follows_redirects(self):
        handler = storage_http._NoRedirect()
        result = handler.redirect_request(
            None, None, 302, "Found", {}, "https://attacker.example.test/"
        )
        self.assertIsNone(result)

    def test_http_status_errors_are_returned_without_following_redirect(self):
        from urllib.error import HTTPError

        response = HTTPError(
            "https://storage.example.test/object", 302, "Found", {}, None
        )
        response.read = lambda limit: b""
        opener = _Opener(None)
        opener.open = lambda request, timeout: (_ for _ in ()).throw(response)
        with patch.object(storage_http, "build_opener", return_value=opener):
            result = storage_http._request_sync(
                "DELETE", "https://storage.example.test/object", {}, None, None, 5
            )
        self.assertEqual(result.status_code, 302)


if __name__ == "__main__":
    unittest.main()
