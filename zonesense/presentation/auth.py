"""Authentication & Role-Based Access Control (FR20, FR21, NFR4, NFR5, NFR13)."""

from __future__ import annotations

from collections.abc import Callable
from functools import wraps
from typing import Any

from flask import current_app, g, jsonify, request, session
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer
from werkzeug.security import check_password_hash, generate_password_hash

from zonesense.data.database import UserORM
from zonesense.domain.models import UserRole

TOKEN_MAX_AGE_SECONDS = 60 * 60 * 12  # 12 hours


def hash_password(plain_password: str) -> str:
    """Hash password with salted PBKDF2-SHA256 (0 plaintext passwords stored — NFR13)."""
    return generate_password_hash(plain_password, method="pbkdf2:sha256:600000")


def verify_password(password_hash: str, plain_password: str) -> bool:
    return check_password_hash(password_hash, plain_password)


def issue_auth_token(user: UserORM) -> str:
    serializer = URLSafeTimedSerializer(current_app.config["SECRET_KEY"], salt="zonesense-auth")
    return serializer.dumps({"user_id": user.user_id, "role": user.role})


def decode_auth_token(token: str) -> dict[str, Any] | None:
    serializer = URLSafeTimedSerializer(current_app.config["SECRET_KEY"], salt="zonesense-auth")
    try:
        data = serializer.loads(token, max_age=TOKEN_MAX_AGE_SECONDS)
        if isinstance(data, dict) and "user_id" in data and "role" in data:
            return data
    except (BadSignature, SignatureExpired):
        return None
    return None


def resolve_authenticated_user() -> UserORM | None:
    """Resolve current user from Bearer token or signed HTTP-only session cookie."""
    repo = current_app.extensions["zonesense"]["repo"]

    auth_header = request.headers.get("Authorization", "")
    if auth_header.startswith("Bearer "):
        token = auth_header[7:].strip()
        payload = decode_auth_token(token)
        if payload:
            return repo.get_user_by_id(str(payload["user_id"]))
        return None

    user_id = session.get("user_id")
    if user_id:
        return repo.get_user_by_id(str(user_id))
    return None


def require_auth(
    *allowed_roles: UserRole,
) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
    """
    Gateway decorator enforcing FR20/NFR4 (authentication) and FR21/NFR5 (role verification)
    before any protected application service executes.
    """

    allowed_values = {r.value for r in allowed_roles}

    def decorator(fn: Callable[..., Any]) -> Callable[..., Any]:
        @wraps(fn)
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            user = resolve_authenticated_user()
            if user is None:
                return (
                    jsonify(
                        {
                            "error": "Authentication required (FR20, NFR4).",
                            "code": "UNAUTHORIZED",
                        }
                    ),
                    401,
                )
            if allowed_values and user.role not in allowed_values:
                audit = current_app.extensions["zonesense"]["audit_logger"]
                audit.log(
                    event_type="ACCESS_DENIED",
                    user_id=user.user_id,
                    action_or_decision=f"{request.method} {request.path}",
                    result=f"denied_for_role={user.role}",
                )
                return (
                    jsonify(
                        {
                            "error": (
                                f"Role '{user.role}' is not authorized for this function (FR21, NFR5)."
                            ),
                            "code": "FORBIDDEN",
                        }
                    ),
                    403,
                )
            g.current_user = user
            return fn(*args, **kwargs)

        return wrapper

    return decorator


def require_sensor_gateway_or_resident(
    fn: Callable[..., Any],
) -> Callable[..., Any]:
    """Allow authenticated Sensor Gateway (API key) or authorized Building Resident to ingest readings."""

    @wraps(fn)
    def wrapper(*args: Any, **kwargs: Any) -> Any:
        expected_key = current_app.config.get("SENSOR_GATEWAY_KEY", "")
        provided_key = request.headers.get("X-Sensor-Gateway-Key", "")
        if expected_key and provided_key and provided_key == expected_key:
            g.current_user = None
            return fn(*args, **kwargs)

        user = resolve_authenticated_user()
        if user is None:
            return (
                jsonify(
                    {
                        "error": "Sensor gateway key or authenticated session required (NFR4).",
                        "code": "UNAUTHORIZED",
                    }
                ),
                401,
            )
        if user.role != UserRole.BUILDING_RESIDENT.value:
            return (
                jsonify(
                    {
                        "error": "Only Building Resident or Sensor Gateway can submit readings (NFR5).",
                        "code": "FORBIDDEN",
                    }
                ),
                403,
            )
        g.current_user = user
        return fn(*args, **kwargs)

    return wrapper
