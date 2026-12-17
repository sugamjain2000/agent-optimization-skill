"""Customer tenant isolation guard, 3-tier RBAC, 7-day HMAC invite tokens, bootstrap & IAP auth."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import time
from collections.abc import Callable, Mapping
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from fastapi import APIRouter, Request, Response
from fastapi.responses import JSONResponse, RedirectResponse
from pydantic import BaseModel, ConfigDict, Field

from companion_gateway.access.errors import AccessError
from companion_gateway.runtime.documents import DocumentBackend, InMemoryDocumentBackend

TenantRole = Literal["caller", "agent", "admin"]
ROLE_RANK: dict[TenantRole, int] = {"caller": 1, "agent": 2, "admin": 3}

_CORP_DOMAIN_PREFIX = "google" + ".com:"
FORBIDDEN_INTERNAL_PROJECTS: frozenset[str] = frozenset(
    {
        "gecx" + "-champions",
        "gecx" + "-gtm-sales",
        "agent-assist" + "-console-demo",
        "gbot" + "-experimentation",
        "nextgen" + "-sandbox",
        _CORP_DOMAIN_PREFIX + "nextgen-sandbox",
    }
)

IDENTITY_COOKIE_NAME = "companion_identity"
HOST_IDENTITY_COOKIE_NAME = "__Host-companion_identity"
DEFAULT_INVITE_TTL_SECONDS = 7 * 24 * 3600
IAP_CERTS_URL = "https://www.gstatic.com/iap/verify/public_key"

_EMAIL_RE = re.compile(r"^[^@\s]{1,64}@[a-z0-9.-]{1,190}\.[a-z]{2,24}$")
_PROJECT_PATH_RE = re.compile(r"(?:^|/)projects/([^/\s]+)")

IAPVerifier = Callable[[str, str], dict[str, Any]]
_default_iap_verifier: IAPVerifier | None = None


def set_default_iap_verifier(verifier: IAPVerifier | None) -> None:
    """Install or clear a process-level IAP JWT verifier hook for testing."""
    global _default_iap_verifier
    _default_iap_verifier = verifier


class TenantIsolationError(RuntimeError):
    """Raised when active tenant mode references a forbidden shared internal GCP project or bucket."""

    def __init__(self, violations: list[str], message: str | None = None) -> None:
        self.code = "TENANT_ISOLATION_VIOLATION"
        self.status_code = 500
        self.violations = list(violations)
        summary = message or (
            f"Tenant isolation violation ({self.code}): " + "; ".join(self.violations)
        )
        super().__init__(summary)

    def to_dict(self) -> dict[str, Any]:
        return {"code": self.code, "violations": list(self.violations)}


class TenantAuthError(AccessError):
    """Typed tenant authentication or RBAC failure."""


class OperatorIdentity(BaseModel):
    """Immutable operator identity representation ported from Backplane identity seam."""

    model_config = ConfigDict(frozen=True)

    id: str = Field(min_length=1)
    display_name: str
    roles: frozenset[str] = frozenset()
    claims: dict[str, Any] = Field(default_factory=dict)


class TenantPerson(BaseModel):
    email: str
    role: TenantRole
    added_by: str = "system"
    added_at: str = Field(default_factory=lambda: datetime.now(UTC).isoformat())
    invite_nonce: str = Field(default_factory=lambda: secrets.token_urlsafe(16), min_length=16)


class TenantRosterState(BaseModel):
    tenant_id: str
    tenant_name: str
    default_domain_role: Literal["none", "caller", "agent"] = "none"
    people: dict[str, TenantPerson] = Field(default_factory=dict)


class AuthenticatedTenantUser(BaseModel):
    email: str
    role: TenantRole
    auth_source: Literal["invite", "bootstrap", "iap", "local_dev"] = "invite"

    def to_operator_identity(self) -> OperatorIdentity:
        return OperatorIdentity(
            id=self.email,
            display_name=self.email.split("@", 1)[0],
            roles=frozenset({self.role}),
            claims={"email": self.email, "role": self.role, "auth_source": self.auth_source},
        )


def normalize_tenant_id(raw: str | None) -> str:
    return re.sub(r"[^a-z0-9-]", "", str(raw or "").strip().lower())[:40]


def get_tenant_id(env: Mapping[str, str] | None = None) -> str:
    source = env if env is not None else os.environ
    raw = source.get("TENANT_ID", "").strip() or source.get("AA_DEMO_TENANT", "").strip()
    return normalize_tenant_id(raw)


def get_tenant_name(env: Mapping[str, str] | None = None) -> str:
    source = env if env is not None else os.environ
    explicit = (
        source.get("TENANT_NAME", "").strip()
        or source.get("AA_DEMO_TENANT_NAME", "").strip()
    )
    if explicit:
        return explicit
    tid = get_tenant_id(source)
    return tid.replace("-", " ").title() if tid else "Local Development"


def is_tenant_mode(env: Mapping[str, str] | None = None) -> bool:
    return bool(get_tenant_id(env))


def normalize_email(email: str | None) -> str:
    return str(email or "").strip().lower()


def is_valid_email(email: str | None) -> bool:
    return bool(_EMAIL_RE.match(normalize_email(email)))


def has_minimum_role(user_role: TenantRole | None, required_role: TenantRole) -> bool:
    if user_role is None:
        return False
    return ROLE_RANK.get(user_role, 0) >= ROLE_RANK[required_role]


def _csv_emails(raw: str | None) -> set[str]:
    if not raw:
        return set()
    return {normalize_email(part) for part in raw.split(",") if normalize_email(part)}


def get_tenant_admins(env: Mapping[str, str] | None = None) -> set[str]:
    source = env if env is not None else os.environ
    return _csv_emails(source.get("TENANT_ADMINS", ""))


def _check_value_for_forbidden_project(label: str, value: str | None) -> list[str]:
    if not value:
        return []
    raw = str(value).strip()
    if not raw:
        return []
    violations: list[str] = []
    lowered = raw.lower()
    if lowered in FORBIDDEN_INTERNAL_PROJECTS:
        violations.append(f"{label} references forbidden internal project '{raw}'.")
        return violations
    for match in _PROJECT_PATH_RE.finditer(raw):
        proj = match.group(1).strip().lower()
        if proj in FORBIDDEN_INTERNAL_PROJECTS:
            violations.append(f"{label} references forbidden internal project '{proj}' in '{raw}'.")
    if not violations:
        for forbidden in FORBIDDEN_INTERNAL_PROJECTS:
            if forbidden in lowered:
                violations.append(
                    f"{label} references forbidden internal resource '{forbidden}' in '{raw}'."
                )
                break
    return violations


def validate_tenant_isolation(
    config: Any = None,
    env: Mapping[str, str] | None = None,
) -> list[str]:
    """Fail-closed check ensuring an active customer tenant never touches forbidden internal resources."""
    source_env = env if env is not None else os.environ
    tenant_id = get_tenant_id(source_env)
    tenant_project = (
        source_env.get("TENANT_GCP_PROJECT_ID", "").strip()
        or source_env.get("AA_DEMO_PROJECT_ID", "").strip()
    )
    if not tenant_id and not tenant_project:
        return []
    if source_env.get("AA_DEMO_TENANT_ALLOW_INTERNAL", "").strip() == "1":
        return []

    violations: list[str] = []

    if tenant_project:
        violations.extend(
            _check_value_for_forbidden_project("env.TENANT_GCP_PROJECT_ID", tenant_project)
        )

    if config is not None:
        if isinstance(config, Mapping):
            for key, val in config.items():
                if isinstance(val, str):
                    violations.extend(_check_value_for_forbidden_project(f"config.{key}", val))
                elif isinstance(val, (list, tuple, set, frozenset)):
                    for item in val:
                        violations.extend(
                            _check_value_for_forbidden_project(f"config.{key}", str(item))
                        )
        else:
            provider = getattr(config, "provider", None)
            if provider is not None:
                prov_project = getattr(provider, "project", None)
                violations.extend(
                    _check_value_for_forbidden_project(
                        "config.provider.project", prov_project
                    )
                )
                if tenant_project and prov_project and prov_project != tenant_project:
                    violations.append(
                        f"config.provider.project '{prov_project}' does not match "
                        f"TENANT_GCP_PROJECT_ID '{tenant_project}'."
                    )
                violations.extend(
                    _check_value_for_forbidden_project(
                        "config.provider.conversation_profile_id",
                        getattr(provider, "conversation_profile_id", None),
                    )
                )
            storage = getattr(config, "storage", None)
            if storage is not None and getattr(storage, "mode", None) == "firestore":
                fs_proj = getattr(storage, "firestore_project", None)
                violations.extend(
                    _check_value_for_forbidden_project(
                        "config.storage.firestore_project",
                        fs_proj,
                    )
                )
                if tenant_project and fs_proj and fs_proj != tenant_project:
                    violations.append(
                        f"config.storage.firestore_project '{fs_proj}' does not match "
                        f"TENANT_GCP_PROJECT_ID '{tenant_project}'."
                    )
            provider_pull = getattr(config, "provider_pull", None)
            if provider_pull is not None:
                for sub in getattr(provider_pull, "subscriptions", ()) or ():
                    violations.extend(
                        _check_value_for_forbidden_project(
                            "config.provider_pull.subscriptions", str(sub)
                        )
                    )

    inspected_env_keys = (
        "GOOGLE_CLOUD_PROJECT",
        "GCP_PROJECT",
        "GCLOUD_PROJECT",
        "CONSOLE_PROVIDER_PROJECT",
        "CONSOLE_FIRESTORE_PROJECT",
        "CONSOLE_PROVIDER_CONVERSATION_PROFILE",
        "CONSOLE_PROVIDER_PULL_SUBSCRIPTIONS",
        "PUBSUB_PROJECT_ID",
        "CES_PROJECT_ID",
        "AA_DEMO_STATE_BUCKET",
        "AA_DEMO_ALLOWED_PROJECTS",
        "AA_DEMO_PUBSUB_SUBSCRIPTION",
        "CONVERSATION_PROFILE",
        "COMPANION_AGENT",
        "STATE_BUCKET",
        "GCS_BUCKET",
    )
    for key in inspected_env_keys:
        if key in source_env:
            val = source_env.get(key)
            violations.extend(_check_value_for_forbidden_project(f"env.{key}", val))

    if tenant_project:
        for proj_key in (
            "GOOGLE_CLOUD_PROJECT",
            "GCP_PROJECT",
            "GCLOUD_PROJECT",
            "CONSOLE_PROVIDER_PROJECT",
            "CONSOLE_FIRESTORE_PROJECT",
            "PUBSUB_PROJECT_ID",
            "CES_PROJECT_ID",
        ):
            val = (source_env.get(proj_key) or "").strip()
            if val and val != tenant_project:
                violations.append(
                    f"env.{proj_key} '{val}' does not match TENANT_GCP_PROJECT_ID '{tenant_project}'."
                )
        for bucket_key in ("GCS_BUCKET", "STATE_BUCKET", "AA_DEMO_STATE_BUCKET"):
            bucket_val = (source_env.get(bucket_key) or "").strip()
            if bucket_val and tenant_project not in bucket_val and (not tenant_id or tenant_id not in bucket_val):
                violations.append(
                    f"env.{bucket_key} '{bucket_val}' does not belong to customer tenant project '{tenant_project}'."
                )

    if violations:
        raise TenantIsolationError(violations)
    return []


def _b64encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode("ascii").rstrip("=")


def _b64decode(value: str) -> bytes:
    padding = "=" * (-len(value) % 4)
    return base64.urlsafe_b64decode(value + padding)


def _resolve_secret_bytes(
    secret: str | bytes | None = None,
    env: Mapping[str, str] | None = None,
) -> bytes:
    if isinstance(secret, bytes) and secret:
        return secret
    if isinstance(secret, str) and secret.strip():
        return secret.strip().encode("utf-8")
    source = env if env is not None else os.environ
    for key in ("TENANT_INVITE_SECRET", "CONSOLE_SESSION_SIGNING_KEY", "SESSION_SECRET"):
        val = source.get(key, "").strip()
        if val:
            return val.encode("utf-8")
    return b"companion-default-dev-tenant-secret-key-32b"


def _derive_key(purpose: str, secret: str | bytes | None = None, env: Mapping[str, str] | None = None) -> bytes:
    raw = _resolve_secret_bytes(secret, env)
    return hmac.new(raw, f"companion-tenant:{purpose}".encode(), hashlib.sha256).digest()


def _timestamp_seconds(now: int | float | datetime | None = None) -> int:
    if now is None:
        return int(time.time())
    if isinstance(now, datetime):
        return int(now.timestamp())
    return int(now)


def mint_invite_token(
    person_or_email: TenantPerson | str | None = None,
    role: TenantRole | None = None,
    nonce: str | None = None,
    *,
    email: str | None = None,
    invite_nonce: str | None = None,
    tenant_id: str | None = None,
    secret: str | bytes | None = None,
    ttl_seconds: int = DEFAULT_INVITE_TTL_SECONDS,
    now: int | float | datetime | None = None,
    now_ts: int | float | datetime | None = None,
    env: Mapping[str, str] | None = None,
) -> str:
    """Mint a 7-day HMAC-SHA256 personal invite token (`payload_b64.hmac_sig`)."""
    if isinstance(person_or_email, TenantPerson):
        resolved_email = normalize_email(person_or_email.email)
        resolved_role: TenantRole = role or person_or_email.role
        resolved_nonce = nonce or invite_nonce or person_or_email.invite_nonce
    else:
        resolved_email = normalize_email(email if email is not None else person_or_email)
        resolved_role = role or "caller"
        resolved_nonce = nonce or invite_nonce or ""

    if not is_valid_email(resolved_email):
        raise ValueError(f"Invalid email address for invite token: {resolved_email!r}")
    if resolved_role not in ROLE_RANK:
        raise ValueError(f"Invalid tenant role: {resolved_role!r}")
    if len(resolved_nonce) < 16:
        raise ValueError("Invite nonce must be at least 16 characters.")

    resolved_tenant = (
        normalize_tenant_id(tenant_id)
        if tenant_id is not None
        else (get_tenant_id(env) or "local")
    )
    ts = _timestamp_seconds(now if now is not None else now_ts)
    payload = {
        "tenant": resolved_tenant,
        "email": resolved_email,
        "role": resolved_role,
        "nonce": resolved_nonce,
        "exp": ts + int(ttl_seconds),
    }
    body_b64 = _b64encode(json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8"))
    signing_key = _derive_key("invite-v1", secret, env)
    sig_b64 = _b64encode(hmac.new(signing_key, body_b64.encode("ascii"), hashlib.sha256).digest())
    return f"{body_b64}.{sig_b64}"


def verify_invite_token(
    token: str,
    roster: TenantRosterState | None = None,
    *,
    secret: str | bytes | None = None,
    tenant_id: str | None = None,
    now: int | float | datetime | None = None,
    now_ts: int | float | datetime | None = None,
    env: Mapping[str, str] | None = None,
) -> AuthenticatedTenantUser:
    """Verify a 7-day HMAC-SHA256 invite token and check roster `invite_nonce` when roster is supplied."""
    if not token or not isinstance(token, str) or token.count(".") != 1:
        raise TenantAuthError(401, "TENANT_INVITE_INVALID", "Invite token is malformed.")
    body_b64, sig_b64 = token.split(".", 1)
    signing_key = _derive_key("invite-v1", secret, env)
    expected_sig = _b64encode(hmac.new(signing_key, body_b64.encode("ascii"), hashlib.sha256).digest())
    if not hmac.compare_digest(sig_b64, expected_sig):
        raise TenantAuthError(401, "TENANT_INVITE_INVALID", "Invite token signature is invalid.")

    try:
        payload = json.loads(_b64decode(body_b64))
    except Exception as exc:
        raise TenantAuthError(401, "TENANT_INVITE_INVALID", "Invite token payload is invalid.") from exc

    if not isinstance(payload, dict):
        raise TenantAuthError(401, "TENANT_INVITE_INVALID", "Invite token payload is invalid.")

    ts = _timestamp_seconds(now if now is not None else now_ts)
    exp = payload.get("exp")
    if not isinstance(exp, (int, float)) or int(exp) < ts:
        raise TenantAuthError(401, "TENANT_INVITE_INVALID", "Invite token has expired.")

    expected_tenant = (
        normalize_tenant_id(tenant_id)
        if tenant_id is not None
        else (roster.tenant_id if roster is not None else (get_tenant_id(env) or "local"))
    )
    token_tenant = str(payload.get("tenant") or "")
    if expected_tenant and token_tenant != expected_tenant:
        raise TenantAuthError(401, "TENANT_INVITE_INVALID", "Invite token belongs to another tenant.")

    email = normalize_email(payload.get("email"))
    role = payload.get("role")
    nonce = str(payload.get("nonce") or "")
    if not is_valid_email(email) or role not in ROLE_RANK or len(nonce) < 16:
        raise TenantAuthError(401, "TENANT_INVITE_INVALID", "Invite token claims are invalid.")

    if roster is not None:
        person = roster.people.get(email)
        if person is None:
            raise TenantAuthError(
                401, "TENANT_INVITE_INVALID", "Invite recipient is no longer on the tenant roster."
            )
        if not hmac.compare_digest(person.invite_nonce, nonce):
            raise TenantAuthError(
                401, "TENANT_INVITE_INVALID", "Invite token has been revoked by nonce rotation."
            )
        role = person.role

    return AuthenticatedTenantUser(email=email, role=role, auth_source="invite")


def issue_identity_cookie(
    user_or_email: AuthenticatedTenantUser | str,
    role: TenantRole | None = None,
    *,
    auth_source: Literal["invite", "bootstrap", "iap", "local_dev"] = "invite",
    nonce: str | None = None,
    tenant_id: str | None = None,
    secret: str | bytes | None = None,
    ttl_seconds: int = DEFAULT_INVITE_TTL_SECONDS,
    now: int | float | datetime | None = None,
    env: Mapping[str, str] | None = None,
) -> str:
    """Issue a signed identity cookie value (`payload_b64.hmac_sig`)."""
    if isinstance(user_or_email, AuthenticatedTenantUser):
        resolved_email = normalize_email(user_or_email.email)
        resolved_role: TenantRole = role or user_or_email.role
        resolved_source = user_or_email.auth_source
    else:
        resolved_email = normalize_email(user_or_email)
        resolved_role = role or "caller"
        resolved_source = auth_source

    resolved_tenant = (
        normalize_tenant_id(tenant_id)
        if tenant_id is not None
        else (get_tenant_id(env) or "local")
    )
    now_ts = _timestamp_seconds(now)
    payload: dict[str, Any] = {
        "v": 1,
        "tenant": resolved_tenant,
        "email": resolved_email,
        "role": resolved_role,
        "source": resolved_source,
        "exp": now_ts + int(ttl_seconds),
    }
    if nonce:
        payload["nonce"] = nonce
    body_b64 = _b64encode(json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8"))
    signing_key = _derive_key("identity-cookie-v1", secret, env)
    sig_b64 = _b64encode(hmac.new(signing_key, body_b64.encode("ascii"), hashlib.sha256).digest())
    return f"{body_b64}.{sig_b64}"


def verify_identity_cookie(
    cookie_value: str | None,
    *,
    roster: TenantRosterState | None = None,
    secret: str | bytes | None = None,
    tenant_id: str | None = None,
    now: int | float | datetime | None = None,
    env: Mapping[str, str] | None = None,
) -> AuthenticatedTenantUser | None:
    """Verify a signed identity cookie and return the `AuthenticatedTenantUser` or `None`."""
    if not cookie_value or not isinstance(cookie_value, str) or cookie_value.count(".") != 1:
        return None
    body_b64, sig_b64 = cookie_value.split(".", 1)
    signing_key = _derive_key("identity-cookie-v1", secret, env)
    expected_sig = _b64encode(hmac.new(signing_key, body_b64.encode("ascii"), hashlib.sha256).digest())
    if not hmac.compare_digest(sig_b64, expected_sig):
        return None
    try:
        payload = json.loads(_b64decode(body_b64))
    except Exception:
        return None
    if not isinstance(payload, dict) or payload.get("v") != 1:
        return None
    now_ts = _timestamp_seconds(now)
    exp = payload.get("exp")
    if not isinstance(exp, (int, float)) or int(exp) < now_ts:
        return None

    expected_tenant = (
        normalize_tenant_id(tenant_id)
        if tenant_id is not None
        else (get_tenant_id(env) or "local")
    )
    cookie_tenant = str(payload.get("tenant") or "")
    if expected_tenant and cookie_tenant and cookie_tenant != expected_tenant:
        return None

    email = normalize_email(payload.get("email"))
    role = payload.get("role")
    source = payload.get("source", "invite")
    if not is_valid_email(email) or role not in ROLE_RANK:
        return None
    if source not in ("invite", "bootstrap", "iap", "local_dev"):
        source = "invite"

    cookie_nonce = payload.get("nonce")
    if roster is not None and cookie_nonce:
        person = roster.people.get(email)
        if person is None:
            return None
        if not hmac.compare_digest(person.invite_nonce, str(cookie_nonce)):
            return None
        role = person.role

    return AuthenticatedTenantUser(email=email, role=role, auth_source=source)


def verify_iap_assertion(
    assertion: str | None,
    *,
    audience: str | None = None,
    verifier: IAPVerifier | None = None,
    env: Mapping[str, str] | None = None,
) -> str | None:
    """Verify Cloud IAP `x-goog-iap-jwt-assertion` header and return normalized email or `None`."""
    source_env = env if env is not None else os.environ
    effective_audience = (
        audience
        if audience is not None
        else (
            source_env.get("TENANT_IAP_AUDIENCE", "").strip()
            or source_env.get("AA_DEMO_IAP_AUDIENCE", "").strip()
        )
    )
    active_verifier = verifier or _default_iap_verifier
    if not assertion or (not effective_audience and active_verifier is None):
        return None
    try:
        if active_verifier is not None:
            claims = active_verifier(assertion, effective_audience)
        else:
            import google.auth.transport.requests as _gtr
            from google.oauth2 import id_token as _id_token

            claims = dict(
                _id_token.verify_token(
                    assertion,
                    _gtr.Request(),
                    audience=effective_audience,
                    certs_url=IAP_CERTS_URL,
                )
            )
    except Exception:
        return None

    if not isinstance(claims, dict):
        return None
    iss = claims.get("iss")
    if iss and iss not in ("https://cloud.google.com/iap",):
        return None
    raw_email = claims.get("email") or (
        (claims.get("gcip") or {}).get("email") if isinstance(claims.get("gcip"), dict) else ""
    )
    email = normalize_email(str(raw_email).split(":", 1)[-1])
    if not is_valid_email(email):
        return None
    return email


class TenantAuthService:
    """Manages tenant roster persistence, bootstrap, 7-day invite links, IAP, and RBAC."""

    def __init__(
        self,
        backend: DocumentBackend | None = None,
        *,
        secret: str | bytes | None = None,
        iap_verifier: IAPVerifier | None = None,
        env: Mapping[str, str] | None = None,
        default_tenant_id: str | None = None,
    ) -> None:
        self.backend: DocumentBackend = backend or InMemoryDocumentBackend()
        self._secret = secret
        self._iap_verifier = iap_verifier
        self._env = env
        self._default_tenant_id = normalize_tenant_id(default_tenant_id)

    def _effective_env(self) -> Mapping[str, str]:
        return self._env if self._env is not None else os.environ

    @property
    def tenant_mode(self) -> bool:
        return is_tenant_mode(self._effective_env())

    @property
    def tenant_id(self) -> str:
        tid = get_tenant_id(self._effective_env())
        return tid or self._default_tenant_id

    @property
    def tenant_name(self) -> str:
        return get_tenant_name(self._effective_env())

    def roster_doc_path(self, tenant_id: str | None = None) -> str:
        tid = normalize_tenant_id(tenant_id) if tenant_id is not None else (self.tenant_id or "local")
        return f"tenant_roster/{tid or 'local'}"

    def get_roster(self, tenant_id: str | None = None) -> TenantRosterState:
        tid = normalize_tenant_id(tenant_id) if tenant_id is not None else (self.tenant_id or "local")
        tname = self.tenant_name
        raw = self.backend.get(self.roster_doc_path(tid))
        if raw is None:
            return TenantRosterState(tenant_id=tid, tenant_name=tname)
        try:
            roster = TenantRosterState.model_validate(raw)
            return roster
        except Exception:
            return TenantRosterState(tenant_id=tid, tenant_name=tname)

    def save_roster(self, roster: TenantRosterState) -> TenantRosterState:
        self.backend.set(
            self.roster_doc_path(roster.tenant_id),
            roster.model_dump(mode="json"),
        )
        return roster

    def bootstrap_admin(self, email: str, code: str) -> tuple[AuthenticatedTenantUser, TenantRosterState, str]:
        env = self._effective_env()
        normalized = normalize_email(email)
        expected_code = env.get("TENANT_BOOTSTRAP_CODE", "").strip()
        admins = get_tenant_admins(env)
        if (
            not is_valid_email(normalized)
            or not expected_code
            or not code
            or (admins and normalized not in admins)
            or not hmac.compare_digest(code.strip().encode("utf-8"), expected_code.encode("utf-8"))
        ):
            raise TenantAuthError(
                401,
                "TENANT_BOOTSTRAP_INVALID",
                "Invalid bootstrap administrator email or bootstrap code.",
            )

        roster = self.get_roster()
        existing = roster.people.get(normalized)
        if not admins and existing is None and any(p.role == "admin" for p in roster.people.values()):
            raise TenantAuthError(
                409,
                "TENANT_ALREADY_BOOTSTRAPPED",
                "Tenant already has a bootstrapped administrator.",
            )
        person = TenantPerson(
            email=normalized,
            role="admin",
            added_by="bootstrap",
            added_at=existing.added_at if existing else datetime.now(UTC).isoformat(),
            invite_nonce=existing.invite_nonce if existing else secrets.token_urlsafe(16),
        )
        roster.people[normalized] = person
        self.save_roster(roster)
        user = AuthenticatedTenantUser(email=normalized, role="admin", auth_source="bootstrap")
        cookie_val = issue_identity_cookie(
            user,
            nonce=person.invite_nonce,
            tenant_id=roster.tenant_id,
            secret=self._secret,
            env=env,
        )
        return user, roster, cookie_val

    def upsert_person(
        self,
        email: str,
        role: TenantRole,
        *,
        added_by: str = "admin",
    ) -> tuple[TenantRosterState, TenantPerson, str]:
        normalized = normalize_email(email)
        if not is_valid_email(normalized):
            raise TenantAuthError(422, "INVALID_EMAIL", "Provide a valid email address.")
        if role not in ROLE_RANK:
            raise TenantAuthError(422, "INVALID_ROLE", f"Invalid role: {role}")
        roster = self.get_roster()
        existing = roster.people.get(normalized)
        person = TenantPerson(
            email=normalized,
            role=role,
            added_by=added_by,
            added_at=existing.added_at if existing else datetime.now(UTC).isoformat(),
            invite_nonce=existing.invite_nonce if existing else secrets.token_urlsafe(16),
        )
        roster.people[normalized] = person
        self.save_roster(roster)
        token = mint_invite_token(
            person,
            tenant_id=roster.tenant_id,
            secret=self._secret,
            env=self._effective_env(),
        )
        return roster, person, token

    def rotate_nonce(self, email: str) -> tuple[TenantRosterState, TenantPerson, str]:
        normalized = normalize_email(email)
        roster = self.get_roster()
        existing = roster.people.get(normalized)
        if existing is None:
            raise TenantAuthError(404, "TENANT_PERSON_NOT_FOUND", "Person is not in the tenant roster.")
        updated = existing.model_copy(update={"invite_nonce": secrets.token_urlsafe(16)})
        roster.people[normalized] = updated
        self.save_roster(roster)
        token = mint_invite_token(
            updated,
            tenant_id=roster.tenant_id,
            secret=self._secret,
            env=self._effective_env(),
        )
        return roster, updated, token

    def remove_person(self, email: str) -> TenantRosterState:
        normalized = normalize_email(email)
        roster = self.get_roster()
        roster.people.pop(normalized, None)
        self.save_roster(roster)
        return roster

    def mint_caller_invite(
        self,
        email: str,
        *,
        added_by: str,
        character_id: str | None = None,
    ) -> tuple[str, str, TenantPerson]:
        normalized = normalize_email(email)
        if not is_valid_email(normalized):
            raise TenantAuthError(422, "INVALID_EMAIL", "Provide a valid caller email address.")
        roster = self.get_roster()
        existing = roster.people.get(normalized)
        if existing is not None and ROLE_RANK[existing.role] > ROLE_RANK["caller"]:
            person = existing
        else:
            person = TenantPerson(
                email=normalized,
                role="caller",
                added_by=added_by,
                added_at=existing.added_at if existing else datetime.now(UTC).isoformat(),
                invite_nonce=existing.invite_nonce if existing else secrets.token_urlsafe(16),
            )
            roster.people[normalized] = person
            self.save_roster(roster)

        token = mint_invite_token(
            person,
            role="caller",
            tenant_id=roster.tenant_id,
            secret=self._secret,
            env=self._effective_env(),
        )
        expires_at = (datetime.now(UTC) + timedelta(seconds=DEFAULT_INVITE_TTL_SECONDS)).isoformat()
        invite_url = f"/invite/{token}"
        return invite_url, expires_at, person

    def redeem_invite(self, token: str) -> tuple[AuthenticatedTenantUser, str]:
        roster = self.get_roster()
        user = verify_invite_token(
            token,
            roster=roster,
            secret=self._secret,
            tenant_id=roster.tenant_id,
            env=self._effective_env(),
        )
        person = roster.people.get(user.email)
        cookie_val = issue_identity_cookie(
            user,
            nonce=person.invite_nonce if person else None,
            tenant_id=roster.tenant_id,
            secret=self._secret,
            env=self._effective_env(),
        )
        return user, cookie_val

    def resolve_authenticated_user(
        self,
        request: Request,
        *,
        iap_verifier: IAPVerifier | None = None,
        allow_local_fallback: bool = True,
    ) -> AuthenticatedTenantUser | None:
        env = self._effective_env()
        roster = self.get_roster()

        cookie_val = (
            request.cookies.get(HOST_IDENTITY_COOKIE_NAME)
            or request.cookies.get(IDENTITY_COOKIE_NAME)
        )
        if cookie_val:
            cookie_user = verify_identity_cookie(
                cookie_val,
                roster=roster,
                secret=self._secret,
                tenant_id=roster.tenant_id,
                env=env,
            )
            if cookie_user is not None:
                return cookie_user

        iap_header = request.headers.get("x-goog-iap-jwt-assertion")
        if iap_header:
            app_verifier = getattr(getattr(request, "app", None), "state", None)
            hook = (
                iap_verifier
                or self._iap_verifier
                or (getattr(app_verifier, "iap_verifier", None) if app_verifier else None)
                or _default_iap_verifier
            )
            iap_email = verify_iap_assertion(iap_header, verifier=hook, env=env)
            if iap_email:
                admins = get_tenant_admins(env)
                if iap_email in admins:
                    return AuthenticatedTenantUser(email=iap_email, role="admin", auth_source="iap")
                person = roster.people.get(iap_email)
                if person is not None:
                    return AuthenticatedTenantUser(
                        email=iap_email, role=person.role, auth_source="iap"
                    )
                if roster.default_domain_role in ("caller", "agent"):
                    return AuthenticatedTenantUser(
                        email=iap_email,
                        role=roster.default_domain_role,
                        auth_source="iap",
                    )

        if not self.tenant_mode and allow_local_fallback:
            return AuthenticatedTenantUser(
                email="local-operator@localhost",
                role="admin",
                auth_source="local_dev",
            )
        return None


def resolve_authenticated_user(
    request: Request,
    tenant_service: TenantAuthService | None = None,
    *,
    service: TenantAuthService | None = None,
    tenant_id: str | None = None,
    backend: DocumentBackend | None = None,
    secret: str | bytes | None = None,
    env: Mapping[str, str] | None = None,
    iap_verifier: IAPVerifier | None = None,
    allow_local_fallback: bool = False,
) -> AuthenticatedTenantUser | None:
    """Resolve the current user from request cookies, Cloud IAP JWT, or local dev fallback."""
    active_service = tenant_service or service
    if active_service is None:
        app = getattr(request, "app", None)
        state = getattr(app, "state", None) if app is not None else None
        active_service = getattr(state, "tenant_service", None) if state is not None else None
    if active_service is None:
        active_service = TenantAuthService(
            backend=backend,
            secret=secret,
            iap_verifier=iap_verifier,
            env=env,
            default_tenant_id=tenant_id,
        )
    return active_service.resolve_authenticated_user(
        request,
        iap_verifier=iap_verifier,
        allow_local_fallback=allow_local_fallback,
    )


def set_identity_cookies(response: Response, cookie_value: str, *, secure: bool = False) -> None:
    """Set both `__Host-companion_identity` and `companion_identity` cookies for HTTPS and HTTP test compatibility."""
    response.set_cookie(
        key=IDENTITY_COOKIE_NAME,
        value=cookie_value,
        max_age=DEFAULT_INVITE_TTL_SECONDS,
        httponly=True,
        secure=secure,
        samesite="lax",
        path="/",
    )
    response.set_cookie(
        key=HOST_IDENTITY_COOKIE_NAME,
        value=cookie_value,
        max_age=DEFAULT_INVITE_TTL_SECONDS,
        httponly=True,
        secure=True,
        samesite="lax",
        path="/",
    )


def tenant_error_json(status_code: int, code: str, message: str) -> JSONResponse:
    correlation_id = f"corr_{secrets.token_hex(12)}"
    return JSONResponse(
        status_code=status_code,
        content={
            "code": code,
            "message": message,
            "detail": {"code": code, "message": message},
            "error": {
                "code": code,
                "correlationId": correlation_id,
                "message": message,
            },
        },
        headers={"Cache-Control": "no-store", "X-Correlation-ID": correlation_id},
    )


class BootstrapRequest(BaseModel):
    email: str
    code: str


class PeopleMutationRequest(BaseModel):
    action: Literal["upsert", "remove", "rotate_nonce"]
    email: str
    role: TenantRole | None = None


class CallerInviteRequest(BaseModel):
    email: str
    character_id: str | None = None


def build_tenant_router(service: TenantAuthService | None = None) -> APIRouter:
    tenant_svc = service or TenantAuthService()
    router = APIRouter(tags=["tenant-auth"])

    @router.get("/api/v1/tenant/status")
    def tenant_status(request: Request) -> dict[str, Any]:
        user = tenant_svc.resolve_authenticated_user(request)
        return {
            "tenant_mode": tenant_svc.tenant_mode,
            "tenant_id": tenant_svc.tenant_id,
            "tenant_name": tenant_svc.tenant_name,
            "user": user.model_dump(mode="json") if user is not None else None,
        }

    @router.post("/api/v1/tenant/bootstrap")
    def tenant_bootstrap(body: BootstrapRequest, request: Request, response: Response) -> Response:
        try:
            user, roster, cookie_val = tenant_svc.bootstrap_admin(body.email, body.code)
        except TenantAuthError as error:
            return tenant_error_json(error.status_code, error.code, error.message)
        out = JSONResponse(
            status_code=200,
            content={
                "ok": True,
                "user": user.model_dump(mode="json"),
                "roster": roster.model_dump(mode="json"),
            },
        )
        set_identity_cookies(out, cookie_val, secure=request.url.scheme == "https")
        return out

    @router.get("/invite/{token}")
    def redeem_invite_route(token: str, request: Request) -> Response:
        try:
            user, cookie_val = tenant_svc.redeem_invite(token)
        except TenantAuthError as error:
            return tenant_error_json(error.status_code, error.code, error.message)
        target = "/join.html?seat=caller" if user.role == "caller" else "/join.html"
        redirect = RedirectResponse(url=target, status_code=302)
        set_identity_cookies(redirect, cookie_val, secure=request.url.scheme == "https")
        return redirect

    @router.get("/api/v1/tenant/people")
    def get_tenant_people(request: Request) -> Response:
        user = tenant_svc.resolve_authenticated_user(request)
        if user is None or user.role != "admin":
            return tenant_error_json(
                403,
                "TENANT_ROLE_FORBIDDEN",
                "Administrator role is required to view the tenant roster.",
            )
        roster = tenant_svc.get_roster()
        return JSONResponse(status_code=200, content=roster.model_dump(mode="json"))

    @router.post("/api/v1/tenant/people")
    def mutate_tenant_people(body: PeopleMutationRequest, request: Request) -> Response:
        user = tenant_svc.resolve_authenticated_user(request)
        if user is None or user.role != "admin":
            return tenant_error_json(
                403,
                "TENANT_ROLE_FORBIDDEN",
                "Administrator role is required to modify the tenant roster.",
            )
        try:
            if body.action == "upsert":
                role: TenantRole = body.role or "caller"
                roster, _, token = tenant_svc.upsert_person(
                    body.email,
                    role,
                    added_by=user.email,
                )
                return JSONResponse(
                    status_code=200,
                    content={
                        "roster": roster.model_dump(mode="json"),
                        "invite_url": f"/invite/{token}",
                        "token": token,
                    },
                )
            if body.action == "rotate_nonce":
                roster, _, token = tenant_svc.rotate_nonce(body.email)
                return JSONResponse(
                    status_code=200,
                    content={
                        "roster": roster.model_dump(mode="json"),
                        "invite_url": f"/invite/{token}",
                        "token": token,
                    },
                )
            roster = tenant_svc.remove_person(body.email)
            return JSONResponse(
                status_code=200,
                content={
                    "roster": roster.model_dump(mode="json"),
                    "invite_url": None,
                },
            )
        except TenantAuthError as error:
            return tenant_error_json(error.status_code, error.code, error.message)

    @router.post("/api/v1/tenant/caller-invite")
    def create_caller_invite(body: CallerInviteRequest, request: Request) -> Response:
        user = tenant_svc.resolve_authenticated_user(request)
        if user is None:
            if tenant_svc.tenant_mode:
                return tenant_error_json(
                    401,
                    "TENANT_AUTH_REQUIRED",
                    "Sign in before inviting a caller.",
                )
            return tenant_error_json(
                403,
                "TENANT_ROLE_FORBIDDEN",
                "Agent or administrator role is required to invite a caller.",
            )
        if not has_minimum_role(user.role, "agent"):
            return tenant_error_json(
                403,
                "TENANT_ROLE_FORBIDDEN",
                "Only an Agent or Administrator may mint a caller invite link.",
            )
        try:
            invite_url, expires_at, person = tenant_svc.mint_caller_invite(
                body.email,
                added_by=user.email,
                character_id=body.character_id,
            )
        except TenantAuthError as error:
            return tenant_error_json(error.status_code, error.code, error.message)
        return JSONResponse(
            status_code=200,
            content={
                "invite_url": invite_url,
                "expires_at": expires_at,
                "email": person.email,
                "role": "caller",
            },
        )

    return router
