import asyncio
import json
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, Request, build_opener


class StorageHTTPError(Exception):
    """A network-level failure while communicating with Supabase Storage."""


class StorageResponse:
    def __init__(self, status_code: int, body: bytes):
        self.status_code = status_code
        self._body = body

    def json(self):
        return json.loads(self._body.decode("utf-8"))


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        # Storage endpoints must not redirect service-role credentials elsewhere.
        return None


def _request_sync(
    method: str,
    url: str,
    headers: dict[str, str],
    data: bytes | None,
    json_body: dict | None,
    timeout: float,
) -> StorageResponse:
    request_headers = {"Accept-Encoding": "identity", **headers}
    payload = data
    if json_body is not None:
        payload = json.dumps(json_body, separators=(",", ":")).encode("utf-8")
        request_headers.setdefault("Content-Type", "application/json")

    request = Request(url, data=payload, headers=request_headers, method=method)
    opener = build_opener(_NoRedirect())
    try:
        with opener.open(request, timeout=timeout) as response:
            return StorageResponse(response.status, response.read(1024 * 1024 + 1))
    except HTTPError as response:
        # HTTP status failures are returned to the caller for endpoint-specific handling.
        try:
            return StorageResponse(response.code, response.read(1024 * 1024 + 1))
        finally:
            response.close()
    except (URLError, TimeoutError, OSError) as exc:
        raise StorageHTTPError("Supabase Storage request failed.") from exc


async def storage_request(
    method: str,
    url: str,
    *,
    headers: dict[str, str],
    data: bytes | None = None,
    json_body: dict | None = None,
    timeout: float = 20,
) -> StorageResponse:
    """Run blocking stdlib HTTP I/O off the event loop with redirects disabled."""
    return await asyncio.to_thread(
        _request_sync, method, url, headers, data, json_body, timeout
    )
