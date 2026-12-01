"""Authentication for the machine-to-machine ZSXQ history endpoint.

The caller identity and signing secret are provisioned per tenant and stored
in ``zsxq_history_api_clients``. No app credential is read from environment
variables.
"""

from __future__ import annotations

import hashlib
import hmac
import time

from flask import g, request

from services.zsxq_history_api_client_service import (
    ANALYSIS_WRITE_SCOPE,
    HISTORY_SCOPE,
    resolve_history_api_client,
)


HISTORY_ENDPOINT_PATH = "/api/v1/zsxq/browser-import/history"
ANALYSIS_PUSH_ENDPOINT_PATH = "/api/v1/zsxq-analysis/runs/push"
MAX_HEADER_VALUE_LENGTH = 512
HISTORY_TIMESTAMP_TOLERANCE_SECONDS = 300
_CLIENT_CACHE_KEY = "_zsxq_history_api_client_cache"


def _bounded_header(*names: str) -> str:
    values = [str(request.headers.get(name) or "").strip() for name in names]
    values = [value for value in values if value]
    if not values or len(values[0]) > MAX_HEADER_VALUE_LENGTH:
        return ""
    # X-API-Key remains a compatibility alias for X-App-Id, but conflicting
    # aliases are rejected.
    if len(set(values)) != 1:
        return ""
    return values[0]


def authenticated_service_client(
    *,
    required_scope: str = HISTORY_SCOPE,
    expected_path: str = HISTORY_ENDPOINT_PATH,
):
    """Return the validated DB client for this request, or ``None``."""

    req_obj = request._get_current_object()
    cache = getattr(req_obj, _CLIENT_CACHE_KEY, None)
    if cache is None:
        cache = {}
        setattr(req_obj, _CLIENT_CACHE_KEY, cache)
    cache_key = (request.method.upper(), request.path, required_scope, expected_path)
    if cache_key in cache:
        return cache[cache_key]

    if request.method.upper() != "POST" or request.path != expected_path:
        cache[cache_key] = None
        return None

    app_id = _bounded_header("X-App-Id", "X-API-Key")
    timestamp_text = _bounded_header("X-Timestamp")
    signature = _bounded_header("X-Signature").lower()
    if not app_id or not timestamp_text or not signature:
        cache[cache_key] = None
        return None

    try:
        timestamp = int(timestamp_text)
    except (TypeError, ValueError):
        cache[cache_key] = None
        return None
    if abs(time.time() - timestamp) > HISTORY_TIMESTAMP_TOLERANCE_SECONDS:
        cache[cache_key] = None
        return None

    try:
        resolved = resolve_history_api_client(app_id)
    except Exception:
        # An unavailable or not-yet-migrated credential table must fail closed
        # rather than turning the project-wide auth guard into a 500.
        try:
            from models import db
            db.session.rollback()
        except Exception:
            pass
        cache[cache_key] = None
        return None
    if not resolved:
        cache[cache_key] = None
        return None
    client, secret = resolved
    scopes = client.scopes if isinstance(client.scopes, list) else []
    if required_scope not in {str(scope).strip() for scope in scopes}:
        cache[cache_key] = None
        return None

    body = request.get_data(cache=True)
    body_hash = hashlib.sha256(body).hexdigest()
    signing_string = "\n".join(
        [app_id, timestamp_text, request.method.upper(), request.path, body_hash]
    )
    expected_signature = hmac.new(
        secret.encode("utf-8"),
        signing_string.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    if not hmac.compare_digest(signature, expected_signature):
        cache[cache_key] = None
        return None

    cache[cache_key] = client
    return client


def is_valid_service_request(
    *,
    required_scope: str = HISTORY_SCOPE,
    expected_path: str = HISTORY_ENDPOINT_PATH,
) -> bool:
    return (
        authenticated_service_client(
            required_scope=required_scope,
            expected_path=expected_path,
        )
        is not None
    )


__all__ = [
    "ANALYSIS_PUSH_ENDPOINT_PATH",
    "ANALYSIS_WRITE_SCOPE",
    "HISTORY_ENDPOINT_PATH",
    "HISTORY_TIMESTAMP_TOLERANCE_SECONDS",
    "authenticated_service_client",
    "is_valid_service_request",
]
