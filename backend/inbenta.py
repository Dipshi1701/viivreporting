import hashlib
import hmac
import json
import logging
import os
import re
import threading
import time
from urllib.error import HTTPError, URLError
from urllib.parse import (
    parse_qs,
    quote,
    quote_plus,
    unquote_plus,
    urlencode,
    urlparse,
)
from urllib.request import Request, urlopen

from .config import (
    AUTH_URL,
    PAGE_LENGTH,
    PROPERTIES,
    REPORTING_BASE_URL,
    REPORTING_URL,
)
from .errors import InbentaAPIError


logger = logging.getLogger(__name__)
_cached_token = None
_token_expires_at = 0.0
_token_lock = threading.Lock()


def _redact_error_body(body, headers):
    sensitive_values = [
        os.environ.get(name, "")
        for name in (
            "INBENTA_API_KEY",
            "INBENTA_SECRET",
            "INBENTA_SIGNATURE",
            "INBENTA_API_SIGNATURE_KEY",
        )
    ]
    if _cached_token:
        sensitive_values.append(_cached_token)

    for name, value in headers.items():
        if name.lower() in {
            "authorization",
            "x-inbenta-key",
            "x-inbenta-signature",
        }:
            sensitive_values.append(value)
            if name.lower() == "authorization" and " " in value:
                sensitive_values.append(value.split(" ", 1)[1])

    for value in sorted(set(sensitive_values), key=len, reverse=True):
        if value:
            body = body.replace(value, "[REDACTED]")

    body = re.sub(
        r'(?i)(["\']?(?:accessToken|access_token|secret|api_key|signature_key|authorization|x-inbenta-key|x-inbenta-signature)["\']?\s*:\s*)"[^"]*"',
        r'\1"[REDACTED]"',
        body,
    )
    body = re.sub(
        r"(?i)\bBearer\s+[A-Za-z0-9._~+/=-]+",
        "Bearer [REDACTED]",
        body,
    )
    return body[:4000] + ("...[truncated]" if len(body) > 4000 else "")


def _request_json(method, url, headers, body, operation):
    request = Request(url, data=body, headers=headers, method=method)
    try:
        with urlopen(request, timeout=30) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except HTTPError as exc:
        error_body = exc.read().decode("utf-8", errors="replace")
        logger.error(
            "Inbenta %s request failed (HTTP %s); response body: %s",
            operation,
            exc.code,
            _redact_error_body(error_body, headers),
        )
        raise InbentaAPIError(
            f"Inbenta {operation} request failed (HTTP {exc.code})."
        ) from None
    except (URLError, TimeoutError, OSError):
        raise InbentaAPIError(f"Could not reach the Inbenta {operation} API.") from None
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise InbentaAPIError(
            f"Inbenta {operation} API returned invalid JSON."
        ) from None

    if not isinstance(payload, dict):
        raise InbentaAPIError(f"Inbenta {operation} API returned an invalid response.")
    return payload


def get_access_token(request_json=None):
    global _cached_token, _token_expires_at

    api_key = os.environ.get("INBENTA_API_KEY")
    secret = os.environ.get("INBENTA_SECRET")
    if not api_key or not secret:
        raise InbentaAPIError(
            "Set INBENTA_API_KEY and INBENTA_SECRET in the .env file or backend environment."
        )

    now = time.time()
    with _token_lock:
        if _cached_token and now < _token_expires_at:
            return _cached_token

        make_request = request_json or _request_json
        payload = make_request(
            "POST",
            AUTH_URL,
            {
                "Content-Type": "application/json",
                "x-inbenta-key": api_key,
            },
            json.dumps({"secret": secret}).encode("utf-8"),
            "authentication",
        )
        token = payload.get("accessToken")
        if not isinstance(token, str) or not token:
            raise InbentaAPIError(
                "Inbenta authentication response did not contain an access token."
            )

        expiration = payload.get("expiration")
        expires_in = payload.get("expires_in")
        if isinstance(expiration, (int, float)):
            expiry_time = float(expiration)
        elif isinstance(expires_in, (int, float)) and expires_in > 0:
            expiry_time = now + float(expires_in)
        else:
            raise InbentaAPIError(
                "Inbenta authentication response did not contain a valid token expiry."
            )
        if expiry_time <= now:
            raise InbentaAPIError("Inbenta returned an expired access token.")

        _cached_token = token
        _token_expires_at = max(now, expiry_time - 60)
        return token


def sign_reporting_request(url, method, signature_key, timestamp=None):
    timestamp = str(timestamp if timestamp is not None else int(time.time()))
    parsed_url = urlparse(url)
    base_path = urlparse(REPORTING_BASE_URL).path.rstrip("/")
    if not parsed_url.path.startswith(f"{base_path}/"):
        raise InbentaAPIError("Cannot sign a URL outside the Inbenta Reporting API base path.")

    relative_path = parsed_url.path[len(base_path):].lstrip("/")
    encoded_path = quote_plus(relative_path)
    query_params = parse_qs(parsed_url.query)
    query_entries = [
        f"{key}={unquote_plus(json.dumps(query_params[key][-1]))}"
        for key in sorted(query_params)
    ]
    encoded_query = quote("&".join(query_entries), safe="") if query_entries else ""
    base_parts = [
        method.upper(),
        encoded_path,
        encoded_query,
        timestamp,
        "v1",
    ]
    base_string = "&".join(part for part in base_parts if part)
    signature = hmac.new(
        signature_key.encode("utf-8"),
        base_string.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()

    return {
        "x-inbenta-signature": signature,
        "x-inbenta-signature-version": "v1",
        "x-inbenta-timestamp": timestamp,
    }


def _parse_page(payload, requested_offset):
    records = payload.get("results")
    total_count = payload.get("total_count")
    response_offset = payload.get("offset", requested_offset)
    response_length = payload.get("length", PAGE_LENGTH)

    if not isinstance(records, list):
        raise InbentaAPIError("Inbenta sessions response did not contain a results list.")
    if not isinstance(total_count, int) or total_count < 0:
        raise InbentaAPIError("Inbenta sessions response contained an invalid total_count.")
    if not isinstance(response_offset, int) or response_offset != requested_offset:
        raise InbentaAPIError("Inbenta sessions response contained an unexpected offset.")
    if not isinstance(response_length, int) or response_length < 0:
        raise InbentaAPIError("Inbenta sessions response contained an invalid length.")
    if len(records) > PAGE_LENGTH or len(records) > response_length:
        raise InbentaAPIError("Inbenta sessions response exceeded the requested page length.")
    return records, total_count, response_offset


def fetch_events(environments, access_token, api_key, signature_key, request_json=None):
    make_request = request_json or _request_json
    all_records = []
    offset = 0
    expected_total = None

    while expected_total is None or offset < expected_total:
        query = urlencode(
            {
                "env": ",".join(environments),
                "properties": ",".join(PROPERTIES),
                "offset": offset,
                "length": PAGE_LENGTH,
            },
            safe=",",
        )
        url = f"{REPORTING_URL}?{query}"
        headers = {
            "Authorization": f"Bearer {access_token}",
            "x-inbenta-key": api_key,
        }
        headers.update(sign_reporting_request(url, "GET", signature_key))
        payload = make_request("GET", url, headers, None, "sessions")
        records, total_count, response_offset = _parse_page(payload, offset)

        if expected_total is None:
            expected_total = total_count
        elif total_count != expected_total:
            raise InbentaAPIError("Inbenta sessions total_count changed during pagination.")
        if not records and response_offset < total_count:
            raise InbentaAPIError(
                "Inbenta sessions API returned an empty page before total_count was reached."
            )

        all_records.extend(records)
        offset = response_offset + len(records)

    return all_records
