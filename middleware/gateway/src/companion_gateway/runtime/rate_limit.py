"""Restart-safe, privacy-safe fixed-window limits for ordinary mutations."""

from __future__ import annotations

import hashlib
import hmac
import math
import re
from dataclasses import dataclass
from datetime import datetime, timedelta

from companion_gateway.runtime.documents import Document, DocumentBackend, DocumentTransaction

_SAFE_NAME = re.compile(r"^[a-z][a-z0-9-]{0,62}$")
_SAFE_NAMESPACE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$")
_DIGEST = re.compile(r"^[0-9a-f]{64}$")
_COUNTER_SCHEMA = "ordinary_rate_v1"
_COUNTER_FIELDS = frozenset({"schema_version", "action", "policy", "count", "window_started_at"})


class RateLimitExceeded(RuntimeError):
    """A safe public limit result with an integer HTTP retry delay."""

    status_code = 429
    code = "RATE_LIMITED"
    message = "Too many requests. Try again shortly."

    def __init__(self, retry_after_seconds: int) -> None:
        self.retry_after_seconds = retry_after_seconds
        super().__init__(self.code)


class RateLimitUnavailable(RuntimeError):
    """Counter truth was unavailable or invalid; costly work must fail closed."""

    status_code = 503
    code = "RATE_LIMIT_UNAVAILABLE"
    message = "Request limits are unavailable. Try again."

    def __init__(self) -> None:
        super().__init__(self.code)


@dataclass(frozen=True, slots=True)
class RatePolicy:
    name: str
    limit: int
    window: timedelta

    def __post_init__(self) -> None:
        if _SAFE_NAME.fullmatch(self.name) is None:
            raise ValueError("rate policy name is invalid")
        if isinstance(self.limit, bool) or self.limit < 1:
            raise ValueError("rate policy limit is invalid")
        if not timedelta(0) < self.window <= timedelta(days=1):
            raise ValueError("rate policy window is invalid")


@dataclass(frozen=True, slots=True)
class RateCheck:
    subject: str
    action: str
    policies: tuple[RatePolicy, ...]

    def __post_init__(self) -> None:
        if _DIGEST.fullmatch(self.subject) is None:
            raise ValueError("rate subject is invalid")
        if _SAFE_NAME.fullmatch(self.action) is None:
            raise ValueError("rate action is invalid")
        if not self.policies:
            raise ValueError("rate policies are required")
        if len({policy.name for policy in self.policies}) != len(self.policies):
            raise ValueError("rate policy names must be unique")


class SharedRateLimiter:
    """Keep all ordinary-operation counters in the application document store."""

    def __init__(self, backend: DocumentBackend, *, namespace: str, hmac_key: bytes) -> None:
        if _SAFE_NAMESPACE.fullmatch(namespace) is None:
            raise ValueError("rate limit namespace is invalid")
        if len(hmac_key) < 32:
            raise ValueError("rate limit HMAC key is too short")
        self.backend = backend
        self.namespace = namespace
        self._hmac_key = bytes(hmac_key)
        self._root = f"namespaces/{namespace}/rateLimitCounters"

    def subject(self, purpose: str, value: str) -> str:
        if _SAFE_NAME.fullmatch(purpose) is None or not value:
            raise ValueError("rate limit subject input is invalid")
        return hmac.new(
            self._hmac_key,
            f"{purpose}:{value}".encode(),
            hashlib.sha256,
        ).hexdigest()

    def consume(self, checks: tuple[RateCheck, ...], *, now: datetime) -> None:
        if not checks:
            raise ValueError("at least one rate check is required")
        if now.tzinfo is None or now.utcoffset() is None:
            raise ValueError("rate limit clock must be timezone-aware")

        requested: dict[str, tuple[str, RatePolicy]] = {}
        for check in checks:
            for policy in check.policies:
                path = self._path(check.subject, check.action, policy.name)
                identity = (check.action, policy)
                existing = requested.get(path)
                if existing is not None and existing != identity:
                    raise ValueError("rate limit counter identity conflicts")
                requested[path] = identity

        def apply(transaction: DocumentTransaction) -> None:
            pending: list[tuple[str, Document]] = []
            retry_after: list[int] = []
            for path, (action, policy) in requested.items():
                started_at, count = self._read_counter(
                    transaction.get(path),
                    action=action,
                    policy=policy,
                    now=now,
                )
                if started_at + policy.window <= now:
                    started_at = now
                    count = 0
                if count >= policy.limit:
                    retry_after.append(max(1, math.ceil((started_at + policy.window - now).total_seconds())))
                pending.append(
                    (
                        path,
                        {
                            "schema_version": _COUNTER_SCHEMA,
                            "action": action,
                            "policy": policy.name,
                            "count": count + 1,
                            "window_started_at": started_at,
                        },
                    )
                )
            if retry_after:
                raise RateLimitExceeded(max(retry_after))
            for path, value in pending:
                transaction.set(path, value)

        try:
            self.backend.run_transaction(apply)
        except (RateLimitExceeded, RateLimitUnavailable):
            raise
        except Exception:
            raise RateLimitUnavailable() from None

    def _read_counter(
        self,
        value: Document | None,
        *,
        action: str,
        policy: RatePolicy,
        now: datetime,
    ) -> tuple[datetime, int]:
        if value is None:
            return now, 0
        started_at = value.get("window_started_at")
        count = value.get("count")
        if (
            set(value) != _COUNTER_FIELDS
            or value.get("schema_version") != _COUNTER_SCHEMA
            or value.get("action") != action
            or value.get("policy") != policy.name
            or isinstance(count, bool)
            or not isinstance(count, int)
            or count < 0
            or not isinstance(started_at, datetime)
            or started_at.tzinfo is None
            or started_at.utcoffset() is None
            or started_at > now
        ):
            raise RateLimitUnavailable()
        return started_at, count

    def _path(self, subject: str, action: str, policy: str) -> str:
        identity = hashlib.sha256(f"{subject}:{action}:{policy}".encode()).hexdigest()
        return f"{self._root}/{identity}"


@dataclass(frozen=True, slots=True)
class OrdinaryRateLimits:
    new_sessions_per_ten_minutes: int = 20
    new_sessions_burst_per_minute: int = 12
    lifecycle_per_minute: int = 12
    messages_per_minute: int = 60
    messages_burst_per_ten_seconds: int = 10
    companion_per_minute: int = 12
    feedback_per_minute: int = 10

    def __post_init__(self) -> None:
        maxima = (20, 12, 12, 60, 10, 12, 10)
        values = (
            self.new_sessions_per_ten_minutes,
            self.new_sessions_burst_per_minute,
            self.lifecycle_per_minute,
            self.messages_per_minute,
            self.messages_burst_per_ten_seconds,
            self.companion_per_minute,
            self.feedback_per_minute,
        )
        if any(
            isinstance(value, bool) or not 1 <= value <= maximum
            for value, maximum in zip(values, maxima, strict=True)
        ):
            raise ValueError("ordinary rate limits are invalid")


class OrdinaryMutationRateFence:
    """Purpose-specific subjects and policies shared by paired and presenter paths."""

    def __init__(self, limiter: SharedRateLimiter, *, limits: OrdinaryRateLimits) -> None:
        self.limiter = limiter
        self.limits = limits
        self._session = (
            RatePolicy("ten-minute", limits.new_sessions_per_ten_minutes, timedelta(minutes=10)),
            RatePolicy("minute-burst", limits.new_sessions_burst_per_minute, timedelta(minutes=1)),
        )
        self._lifecycle = (RatePolicy("minute", limits.lifecycle_per_minute, timedelta(minutes=1)),)
        self._message = (
            RatePolicy("minute", limits.messages_per_minute, timedelta(minutes=1)),
            RatePolicy(
                "ten-second-burst",
                limits.messages_burst_per_ten_seconds,
                timedelta(seconds=10),
            ),
        )
        self._companion = (RatePolicy("minute", limits.companion_per_minute, timedelta(minutes=1)),)
        self._feedback = (RatePolicy("minute", limits.feedback_per_minute, timedelta(minutes=1)),)

    @property
    def backend(self) -> DocumentBackend:
        return self.limiter.backend

    def session(self, *, browser_claim_digest: str, room: str, now: datetime) -> None:
        self.limiter.consume(
            (
                RateCheck(self.limiter.subject("browser", browser_claim_digest), "session", self._session),
                RateCheck(self.limiter.subject("room", room), "session", self._session),
            ),
            now=now,
        )

    def lifecycle(
        self,
        *,
        actor: str,
        now: datetime,
        room: str | None = None,
    ) -> None:
        checks = [
            RateCheck(self.limiter.subject("actor", actor), "lifecycle", self._lifecycle),
        ]
        if room is not None:
            checks.append(RateCheck(self.limiter.subject("room", room), "lifecycle", self._lifecycle))
        self.limiter.consume(tuple(checks), now=now)

    def message(self, *, actor: str, call_id: str, now: datetime) -> None:
        self._call_action("message", self._message, actor=actor, call_id=call_id, now=now)

    def companion(self, *, actor: str, call_id: str, now: datetime) -> None:
        self._call_action("companion", self._companion, actor=actor, call_id=call_id, now=now)

    def feedback(self, *, actor: str, call_id: str, now: datetime) -> None:
        self._call_action("feedback", self._feedback, actor=actor, call_id=call_id, now=now)

    def _call_action(
        self,
        action: str,
        policies: tuple[RatePolicy, ...],
        *,
        actor: str,
        call_id: str,
        now: datetime,
    ) -> None:
        self.limiter.consume(
            (
                RateCheck(self.limiter.subject("actor", actor), action, policies),
                RateCheck(self.limiter.subject("call", call_id), action, policies),
            ),
            now=now,
        )


__all__ = [
    "RateCheck",
    "RateLimitExceeded",
    "RateLimitUnavailable",
    "RatePolicy",
    "OrdinaryMutationRateFence",
    "OrdinaryRateLimits",
    "SharedRateLimiter",
]
