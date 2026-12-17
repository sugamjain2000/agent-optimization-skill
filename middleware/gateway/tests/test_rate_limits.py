"""Durable, privacy-safe ordinary mutation rate fences."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

import pytest

from companion_gateway.runtime.documents import DocumentBackend, InMemoryDocumentBackend
from companion_gateway.runtime.rate_limit import (
    OrdinaryMutationRateFence,
    OrdinaryRateLimits,
    RateCheck,
    RateLimitExceeded,
    RateLimitUnavailable,
    RatePolicy,
    SharedRateLimiter,
)

NOW = datetime(2026, 8, 30, 12, 0, tzinfo=UTC)
KEY = b"r" * 32


def _limiter(backend: DocumentBackend) -> SharedRateLimiter:
    return SharedRateLimiter(backend, namespace="demo-console", hmac_key=KEY)


def test_consume_is_atomic_across_scopes_and_policies_and_resets_at_boundary() -> None:
    backend = InMemoryDocumentBackend()
    limiter = _limiter(backend)
    actor = limiter.subject("actor", "paired:session-private")
    call = limiter.subject("call", "call-private")
    minute = RatePolicy("minute", 2, timedelta(minutes=1))
    burst = RatePolicy("ten-second-burst", 1, timedelta(seconds=10))
    checks = (
        RateCheck(actor, "message", (minute, burst)),
        RateCheck(call, "message", (minute, burst)),
    )

    limiter.consume(checks, now=NOW)
    before = backend.dump()
    with pytest.raises(RateLimitExceeded) as caught:
        limiter.consume(checks, now=NOW + timedelta(seconds=1))

    assert caught.value.retry_after_seconds == 9
    assert backend.dump() == before

    limiter.consume(checks, now=NOW + timedelta(seconds=10))
    assert all(document["count"] in {1, 2} for document in backend.dump().values())


def test_new_limiter_over_same_backend_observes_restart_safe_counter() -> None:
    backend = InMemoryDocumentBackend()
    first = _limiter(backend)
    subject = first.subject("room", "demo-room:1")
    checks = (RateCheck(subject, "lifecycle", (RatePolicy("minute", 1, timedelta(minutes=1)),)),)
    first.consume(checks, now=NOW)

    restarted = _limiter(backend)
    with pytest.raises(RateLimitExceeded):
        restarted.consume(checks, now=NOW + timedelta(seconds=1))


def test_concurrent_consumers_never_over_admit() -> None:
    backend = InMemoryDocumentBackend()
    limiter = _limiter(backend)
    checks = (
        RateCheck(
            limiter.subject("actor", "paired:session-private"),
            "message",
            (RatePolicy("minute", 10, timedelta(minutes=1)),),
        ),
    )

    def consume() -> bool:
        try:
            limiter.consume(checks, now=NOW)
        except RateLimitExceeded:
            return False
        return True

    with ThreadPoolExecutor(max_workers=20) as pool:
        accepted = list(pool.map(lambda _: consume(), range(40)))

    assert sum(accepted) == 10


def test_counter_storage_contains_no_raw_authority_or_content() -> None:
    backend = InMemoryDocumentBackend()
    limiter = _limiter(backend)
    private_values = (
        "browser-private",
        "paired:session-private",
        "call-private",
        "demo-room:1",
        "customer question text",
    )
    limiter.consume(
        tuple(
            RateCheck(
                limiter.subject(purpose, value),
                "companion",
                (RatePolicy("minute", 1, timedelta(minutes=1)),),
            )
            for purpose, value in zip(
                ("browser", "actor", "call", "room", "content"),
                private_values,
                strict=True,
            )
        ),
        now=NOW,
    )

    encoded = repr(backend.dump())
    assert all(value not in encoded for value in private_values)


class _FailingBackend(InMemoryDocumentBackend):
    def run_transaction(self, operation):  # type: ignore[no-untyped-def]
        del operation
        raise RuntimeError("private storage detail")


def test_storage_failure_and_corrupt_or_future_documents_fail_closed() -> None:
    limiter = _limiter(_FailingBackend())
    check = RateCheck(
        limiter.subject("actor", "paired:session-private"),
        "message",
        (RatePolicy("minute", 1, timedelta(minutes=1)),),
    )
    with pytest.raises(RateLimitUnavailable) as storage:
        limiter.consume((check,), now=NOW)
    assert "private storage detail" not in str(storage.value)

    backend = InMemoryDocumentBackend()
    limiter = _limiter(backend)
    limiter.consume((check,), now=NOW)
    path = next(iter(backend.dump()))
    backend.set(
        path,
        {
            "schema_version": "ordinary_rate_v1",
            "action": "message",
            "policy": "minute",
            "count": -1,
            "window_started_at": NOW,
        },
    )
    with pytest.raises(RateLimitUnavailable):
        limiter.consume((check,), now=NOW)

    backend.set(
        path,
        {
            "schema_version": "ordinary_rate_v1",
            "action": "message",
            "policy": "minute",
            "count": 1,
            "window_started_at": NOW + timedelta(seconds=1),
        },
    )
    with pytest.raises(RateLimitUnavailable):
        limiter.consume((check,), now=NOW)


def test_full_storage_namespace_alphabet_is_accepted() -> None:
    SharedRateLimiter(InMemoryDocumentBackend(), namespace="Demo_1.prod", hmac_key=KEY)


def test_rate_value_objects_reject_ambiguous_or_unbounded_inputs() -> None:
    minute = RatePolicy("minute", 1, timedelta(minutes=1))
    with pytest.raises(ValueError):
        RateCheck("", "message", (minute,))
    with pytest.raises(ValueError):
        RateCheck("f" * 64, "message", (minute, minute))
    with pytest.raises(ValueError):
        RatePolicy("minute", True, timedelta(minutes=1))
    with pytest.raises(ValueError):
        RatePolicy("minute", 0, timedelta(minutes=1))
    with pytest.raises(ValueError):
        RatePolicy("x" * 64, 1, timedelta(minutes=1))
    with pytest.raises(ValueError):
        _limiter(InMemoryDocumentBackend()).consume(
            (RateCheck("f" * 64, "message", (minute,)),),
            now=datetime(2026, 8, 30, 12, 0),
        )
    with pytest.raises(ValueError):
        OrdinaryRateLimits(messages_per_minute=61)


def test_paired_and_presenter_actions_share_call_and_room_accounting() -> None:
    backend = InMemoryDocumentBackend()
    fence = OrdinaryMutationRateFence(
        _limiter(backend),
        limits=OrdinaryRateLimits(
            lifecycle_per_minute=1,
            messages_per_minute=1,
            messages_burst_per_ten_seconds=1,
        ),
    )
    fence.lifecycle(actor="paired:caller-private", room="main-room:1", now=NOW)
    with pytest.raises(RateLimitExceeded):
        fence.lifecycle(
            actor="presenter:presenter-private",
            room="main-room:1",
            now=NOW,
        )

    fence.message(actor="paired:agent-private", call_id="call-private", now=NOW)
    with pytest.raises(RateLimitExceeded):
        fence.message(
            actor="presenter:presenter-private",
            call_id="call-private",
            now=NOW,
        )


def test_copied_browser_and_mode_switch_share_session_room_fences() -> None:
    fence = OrdinaryMutationRateFence(
        _limiter(InMemoryDocumentBackend()),
        limits=OrdinaryRateLimits(
            new_sessions_per_ten_minutes=1,
            new_sessions_burst_per_minute=1,
        ),
    )
    fence.session(browser_claim_digest="browser-private", room="main-room:1", now=NOW)
    with pytest.raises(RateLimitExceeded):
        fence.session(
            browser_claim_digest="browser-private",
            room="other-room:1",
            now=NOW,
        )
    with pytest.raises(RateLimitExceeded):
        fence.session(
            browser_claim_digest="presenter-browser-private",
            room="main-room:1",
            now=NOW,
        )
