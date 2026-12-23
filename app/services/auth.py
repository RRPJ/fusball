"""Managed identity verification and application-owned authorization."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal, Protocol, Sequence, cast
from urllib.parse import urlsplit

import httpx
from flask import Request

AuthRole = Literal["reader", "operator", "admin"]
ROLE_PERMISSIONS: dict[AuthRole, frozenset[str]] = {
    "reader": frozenset({"read"}),
    "operator": frozenset({"read", "write"}),
    "admin": frozenset({"read", "write", "admin"}),
}


class AuthenticationError(RuntimeError):
    pass


@dataclass(frozen=True)
class AuthActor:
    subject: str
    display_name: str
    role: AuthRole

    def can(self, permission: str) -> bool:
        return permission in ROLE_PERMISSIONS.get(self.role, frozenset())


class UserRoleStore(Protocol):
    def resolve_actor(self, subject: str) -> AuthActor | None: ...


class RequestAuthenticator(Protocol):
    def authenticate(self, request: Request) -> AuthActor | None: ...


class NeonUserRoleStore:
    def __init__(self, database_url: str):
        self.database_url = database_url

    def resolve_actor(self, subject: str) -> AuthActor | None:
        import psycopg

        with psycopg.connect(self.database_url, autocommit=True) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT provider_subject, display_name, role
                    FROM app_users
                    WHERE provider_subject = %s AND status = 'active'
                    """,
                    (subject,),
                )
                row = cur.fetchone()

        if row is None:
            return None
        role = str(row[2])
        if role not in ROLE_PERMISSIONS:
            raise AuthenticationError(f"unsupported application role: {role}")
        return AuthActor(
            subject=str(row[0]),
            display_name=str(row[1]),
            role=cast(AuthRole, role),
        )


def resolve_managed_display_names(
    database_url: str | None,
    subjects: Sequence[str],
) -> dict[str, str]:
    unique_subjects = sorted({subject.strip() for subject in subjects if subject.strip()})
    if not database_url or not unique_subjects:
        return {}

    import psycopg

    with psycopg.connect(database_url, autocommit=True) as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT provider_subject, display_name
                FROM app_users
                WHERE status = 'active' AND provider_subject = ANY(%s)
                """,
                (unique_subjects,),
            )
            rows = cur.fetchall()

    resolved: dict[str, str] = {}
    for provider_subject, display_name in rows:
        normalized_name = str(display_name).strip() if display_name is not None else ""
        if normalized_name:
            resolved[str(provider_subject)] = normalized_name
    return resolved


class ClerkRequestAuthenticator:
    def __init__(
        self,
        secret_key: str,
        authorized_parties: list[str],
        role_store: UserRoleStore,
    ):
        if not secret_key:
            raise ValueError("Clerk secret key is required")
        if not authorized_parties:
            raise ValueError("at least one Clerk authorized party is required")

        from clerk_backend_api import Clerk
        from clerk_backend_api.security.types import AuthenticateRequestOptions

        self._client = Clerk(bearer_auth=secret_key)
        self._options = AuthenticateRequestOptions(authorized_parties=authorized_parties)
        self._role_store = role_store

    def authenticate(self, request: Request) -> AuthActor | None:
        clerk_request = httpx.Request(
            method=request.method,
            url=request.url,
            headers=dict(request.headers),
        )
        request_state = self._client.authenticate_request(clerk_request, self._options)

        if not request_state.is_signed_in or not request_state.payload:
            return None

        subject = request_state.payload.get("sub")
        if not isinstance(subject, str) or not subject:
            raise AuthenticationError("verified token has no subject")
        return self._role_store.resolve_actor(subject)


_PREVIEW_HOST_RE = re.compile(
    r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)+$"
)


def _normalize_vercel_preview_origin(value: str | None) -> str | None:
    if value is None:
        return None
    raw = value.strip()
    if not raw:
        return None
    if any(ch.isspace() for ch in raw) or "\\" in raw or "?" in raw or "#" in raw:
        raise ValueError(f"malformed Vercel preview origin: {value!r}")

    candidate = raw if "://" in raw else f"https://{raw}"
    parsed = urlsplit(candidate)
    if parsed.scheme.lower() != "https":
        raise ValueError(f"Vercel preview origin must use https: {value!r}")
    if parsed.username is not None or parsed.password is not None or "@" in parsed.netloc:
        raise ValueError(f"malformed Vercel preview origin: {value!r}")
    if parsed.path.rstrip("/") != "" or parsed.query or parsed.fragment:
        raise ValueError(f"malformed Vercel preview origin: {value!r}")

    hostname = (parsed.hostname or "").lower()
    if not _PREVIEW_HOST_RE.match(hostname):
        raise ValueError(f"malformed Vercel preview origin: {value!r}")
    try:
        port = parsed.port
    except ValueError as exc:
        raise ValueError(f"malformed Vercel preview origin: {value!r}") from exc
    if port is not None and not (1 <= port <= 65535):
        raise ValueError(f"malformed Vercel preview origin: {value!r}")
    expected_netloc = f"{hostname}:{port}" if port is not None else hostname
    if parsed.netloc.lower() != expected_netloc:
        raise ValueError(f"malformed Vercel preview origin: {value!r}")

    return f"https://{expected_netloc}"


def resolve_clerk_authorized_parties(
    authorized_parties: str | None,
    *,
    vercel_env: str | None = None,
    vercel_url: str | None = None,
    vercel_branch_url: str | None = None,
) -> list[str]:
    resolved: list[str] = []
    seen: set[str] = set()

    def _add(origin: str | None) -> None:
        if not origin or origin in seen:
            return
        seen.add(origin)
        resolved.append(origin)

    for party in (authorized_parties or "").split(","):
        normalized = party.strip().rstrip("/")
        _add(normalized)

    if vercel_env == "preview":
        for preview_value in (vercel_url, vercel_branch_url):
            _add(_normalize_vercel_preview_origin(preview_value))

    if not resolved:
        raise ValueError("at least one Clerk authorized party is required")
    return resolved


def build_clerk_authenticator(
    *,
    secret_key: str | None,
    authorized_parties: str | None,
    database_url: str | None,
    vercel_env: str | None = None,
    vercel_url: str | None = None,
    vercel_branch_url: str | None = None,
) -> ClerkRequestAuthenticator:
    parties = resolve_clerk_authorized_parties(
        authorized_parties,
        vercel_env=vercel_env,
        vercel_url=vercel_url,
        vercel_branch_url=vercel_branch_url,
    )
    if not secret_key or not database_url:
        raise ValueError("Clerk auth requires CLERK_SECRET_KEY and DATABASE_URL")
    return ClerkRequestAuthenticator(
        secret_key=secret_key,
        authorized_parties=parties,
        role_store=NeonUserRoleStore(database_url),
    )
