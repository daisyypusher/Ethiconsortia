import ipaddress
import json
import re
import socket
import ssl
import urllib.error
import urllib.parse
import urllib.request
from urllib.parse import urlsplit

from cryptography.fernet import Fernet, InvalidToken

from .config import settings


class RestApiError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def _fernet():
    key = settings.school_integration_encryption_key.strip()
    if not key:
        raise RestApiError("secure_storage_unavailable", "School API credential storage is unavailable.")
    try:
        return Fernet(key.encode("ascii"))
    except (ValueError, UnicodeEncodeError) as exc:
        raise RestApiError("secure_storage_unavailable", "School API credential storage is unavailable.") from exc


def encrypt_api_credentials(
    auth_type: str, credential: str, api_key_header: str, project_api_key: str = ""
) -> str:
    payload = json.dumps({
        "auth_type": auth_type,
        "credential": credential,
        "api_key_header": api_key_header,
        "project_api_key": project_api_key,
    }, separators=(",", ":"))
    return _fernet().encrypt(("rest-json-v1:" + payload).encode("utf-8")).decode("ascii")


def decrypt_api_credentials(ciphertext: str) -> dict:
    try:
        clear = _fernet().decrypt(ciphertext.encode("ascii")).decode("utf-8")
        if not clear.startswith("rest-json-v1:"):
            raise ValueError("Unsupported credential format")
        value = json.loads(clear[len("rest-json-v1:"):])
        if value.get("auth_type") not in {"bearer", "api_key"} or not value.get("credential"):
            raise ValueError("Incomplete API credentials")
        # Older saved integrations predate the separate Supabase project API key.
        value.setdefault("project_api_key", "")
        if not isinstance(value["project_api_key"], str):
            raise ValueError("Invalid project API key")
        return value
    except (InvalidToken, UnicodeEncodeError, UnicodeDecodeError, ValueError, TypeError) as exc:
        raise RestApiError("credential_decryption_failed", "The school's API credentials could not be opened.") from exc


def validate_api_base_url(value: str) -> str:
    parsed = urlsplit(value.strip())
    if (
        parsed.scheme != "https"
        or not parsed.hostname
        or parsed.username
        or parsed.password
        or parsed.query
        or parsed.fragment
        or parsed.port not in (None, 443)
    ):
        raise ValueError("Use an HTTPS API base URL on port 443, without embedded credentials, query parameters, or fragments.")
    host = parsed.hostname.rstrip(".")
    if host.lower() in {"localhost", "localhost.localdomain"}:
        raise ValueError("The API host must be publicly reachable.")
    try:
        addresses = [ipaddress.ip_address(host.strip("[]"))]
    except ValueError:
        try:
            addresses = [
                ipaddress.ip_address(item[4][0])
                for item in socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
            ]
        except (OSError, ValueError) as exc:
            raise ValueError("The API hostname could not be resolved.") from exc
    if not addresses or any(not address.is_global for address in addresses):
        raise ValueError("Private, local, and reserved network addresses are blocked for school API connections.")
    return parsed.geturl().rstrip("/")


def _validate_endpoint(endpoint: str) -> str:
    value = endpoint.strip()
    if (
        not value.startswith("/")
        or value.startswith("//")
        or "://" in value
        or "?" in value
        or "#" in value
        or any(part == ".." for part in value.split("/"))
        or len(value) > 512
    ):
        raise ValueError("API endpoints must be relative HTTPS paths beginning with / and cannot contain query strings or fragments.")
    return value


def _json_path(value, path: str):
    path = (path or "").strip()
    if not path or path == "$":
        return value
    if path.startswith("$."):
        path = path[2:]
    elif path.startswith("$"):
        path = path[1:]
    tokens = []
    position = 0
    while position < len(path):
        if path[position] == ".":
            position += 1
            continue
        match = re.match(r"([A-Za-z_][A-Za-z0-9_-]*)|\[(\d+)\]", path[position:])
        if not match:
            raise ValueError("Use a simple JSON path such as data.student.id or data.items[0].id.")
        tokens.append(match.groups())
        position += match.end()
        if position < len(path) and path[position] not in ".[":
            raise ValueError("Use a simple JSON path such as data.student.id or data.items[0].id.")
    current = value
    for key, index in tokens:
        try:
            current = current[int(index)] if index else current[key]
        except (KeyError, IndexError, TypeError, ValueError):
            return None
    return current

class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _request_json(base_url: str, endpoint: str, method: str, request_parameter: str,
                  identifier: str, credentials: dict, allow_not_found: bool = False):
    base_url = validate_api_base_url(base_url)
    endpoint = _validate_endpoint(endpoint)
    url = base_url.rstrip("/") + endpoint
    method = method.upper()
    headers = {"Accept": "application/json", "User-Agent": "Ethiconsortia-School-Verification/1.0"}
    # Supabase Edge Functions require the project API key independently of
    # the function's custom bearer token.
    if credentials.get("project_api_key"):
        headers["apikey"] = credentials["project_api_key"]
    if credentials["auth_type"] == "bearer":
        headers["Authorization"] = "Bearer " + credentials["credential"]
    else:
        headers[credentials["api_key_header"]] = credentials["credential"]
    data = None
    if method == "GET":
        query = urllib.parse.urlencode({request_parameter: identifier})
        url += ("&" if "?" in url else "?") + query
    else:
        headers["Content-Type"] = "application/json"
        parts = request_parameter.split(".")
        if not parts or any(not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_-]{0,78}", part) for part in parts):
            raise RestApiError("invalid_request_mapping", "The configured API identifier request path is invalid.")
        body = {}
        current = body
        for part in parts[:-1]:
            current[part] = {}
            current = current[part]
        current[parts[-1]] = identifier
        data = json.dumps(body).encode("utf-8")
    request = urllib.request.Request(url, data=data, headers=headers, method=method)
    opener = urllib.request.build_opener(
        urllib.request.ProxyHandler({}),
        urllib.request.HTTPSHandler(context=ssl.create_default_context()),
        _NoRedirect(),
    )
    try:
        with opener.open(request, timeout=8) as response:
            content_type = response.headers.get("Content-Type", "").lower()
            payload = response.read(1024 * 1024 + 1)
            if len(payload) > 1024 * 1024:
                raise RestApiError("response_too_large", "The school API response exceeded the 1 MB limit.")
            if response.status < 200 or response.status >= 300:
                raise RestApiError("api_http_error", "The school API returned an unsuccessful response.")
            if "json" not in content_type:
                raise RestApiError("invalid_json_response", "The school API did not return a JSON response.")
            try:
                return json.loads(payload.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                raise RestApiError("invalid_json_response", "The school API returned invalid JSON.") from exc
    except urllib.error.HTTPError as exc:
        if exc.code == 404 and allow_not_found:
            payload = exc.read(1024 * 1024 + 1)
            if len(payload) > 1024 * 1024:
                raise RestApiError("response_too_large", "The school API response exceeded the 1 MB limit.")
            if not payload:
                return None
            content_type = exc.headers.get("Content-Type", "").lower()
            if "json" not in content_type:
                raise RestApiError("invalid_json_response", "The school API did not return a JSON response.")
            try:
                return json.loads(payload.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError) as parse_exc:
                raise RestApiError("invalid_json_response", "The school API returned invalid JSON.") from parse_exc
        if exc.code in (401, 403):
            raise RestApiError("authentication_failed", "The school API rejected its configured credentials.") from exc
        if exc.code == 429:
            raise RestApiError("rate_limited", "The school API rate limit was reached.") from exc
        if 500 <= exc.code <= 599:
            raise RestApiError("api_unavailable", "The school API is temporarily unavailable.") from exc
        raise RestApiError("api_http_error", "The school API rejected the configured endpoint or request.") from exc
    except (urllib.error.URLError, TimeoutError, OSError, ssl.SSLError) as exc:
        raise RestApiError("api_unavailable", "The school API could not be reached securely.") from exc


def test_api_connection(base_url: str, api_config: dict, credentials: dict) -> dict:
    results = {}
    for record_type in ("students", "employees"):
        config = api_config[record_type]
        payload = _request_json(
            base_url, config["endpoint"], config["method"],
            config["request_parameter"], "__ethiconsortia_connection_test__", credentials,
            allow_not_found=True,
        )
        if payload is not None and not isinstance(payload, (dict, list)):
            raise RestApiError("invalid_json_response", "The school API must return a JSON object or array.")
        results[record_type] = "connected"
    return {"api_version": "REST/JSON", "checks": results}


def lookup_rest_record(integration: dict, record_type: str, identifier: str):
    if record_type not in {"students", "employees"}:
        raise ValueError("Unsupported identity record type.")
    api_config = integration["api_config"][record_type]
    mapping = integration["mapping"][record_type]
    payload = _request_json(
        integration["host"], api_config["endpoint"], api_config["method"],
        api_config["request_parameter"], identifier, integration["credentials"], allow_not_found=True,
    )
    record = _json_path(payload, mapping.get("record_path", "$"))
    if record is None:
        return None
    if isinstance(record, list):
        if len(record) != 1:
            return None
        record = record[0]
    if not isinstance(record, dict):
        raise RestApiError("invalid_response_mapping", "The configured JSON record path did not resolve to an object.")
    fields = {
        "ref": mapping["id_path"],
        "full_name": mapping["full_name_path"],
    }
    if record_type == "students":
        fields["status"] = mapping["status_path"]
    else:
        fields.update({
            "role": mapping["role_path"],
            "active": mapping["active_path"],
            "department_id": mapping.get("department_id_path"),
            "department_name": mapping.get("department_name_path"),
        })
    return {
        key: _json_path(record, path) if path else None
        for key, path in fields.items()
    }
