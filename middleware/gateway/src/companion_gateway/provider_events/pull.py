"""Pub/Sub pull ingress for provider events.

REQ-H4: suggestions and lifecycle events reach the gateway by long-polling
Pub/Sub subscriptions, so no environment needs a public endpoint or tunnel. A
plain REST ``:pull`` against ``pubsub.googleapis.com`` long-polls server-side,
so this loops it directly instead of pulling through the ``google-cloud-pubsub``
client library, keeping the dependency surface to the ``httpx``/ADC transport
the rest of ``provider/`` already uses.

Subscriptions may be shared across developers or eval runners, so pulled
messages have three distinct dispositions:
- **Delivered** to a session this server owns: ``:acknowledge``.
- **Released** (not this server's conversation/project, or malformed): NACKed
  via ``:modifyAckDeadline`` with ``ackDeadlineSeconds=0`` so the owner receives
  it immediately, followed by a brief pause when no owned messages arrived.
- **Failed** (transient store/ingest failure): left unacked for redelivery.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable, Sequence
from contextlib import suppress
from dataclasses import dataclass
from typing import Any, Literal, Protocol

import httpx
from pydantic import ValidationError

from companion_gateway.provider.auth import AdcTokenSource
from companion_gateway.provider_events.decoder import decode_provider_event
from companion_gateway.provider_events.models import (
    DecodedProviderEvent,
    ProviderEventKind,
    ProviderIngressDispositionResult,
    ProviderIngressError,
    ProviderIngressRetryableError,
    PubSubEnvelope,
)

logger = logging.getLogger(__name__)

AsyncSleep = Callable[[float], Awaitable[None]]
PullOutcome = Literal["delivered", "released", "failed"]
_PUBSUB_BASE_URL = "https://pubsub.googleapis.com/v1"
_RELEASED_RETRY_REASONS = frozenset({"correlation_pending", "unowned"})


class TokenSource(Protocol):
    async def token(self) -> str: ...


class ProviderEventIngress(Protocol):
    """The exact push ingress port; satisfied by ``ProviderEventApplication``."""

    async def ingest(
        self, event: DecodedProviderEvent
    ) -> ProviderIngressDispositionResult | None: ...


@dataclass(frozen=True, slots=True)
class PullSubscriptionBinding:
    """One pull subscription and the event kind its topic carries."""

    subscription: str
    kind: ProviderEventKind


class _QuietPubSubFilter(logging.Filter):
    """Suppress per-second INFO request noise from httpx against Pub/Sub."""

    def filter(self, record: logging.LogRecord) -> bool:
        return "pubsub.googleapis.com" not in record.getMessage()


def _pad_base64(data: str) -> str:
    """Restore padding a caller may have stripped before validating."""

    return data + "=" * (-len(data) % 4)


class ProviderPullIngress:
    """Long-poll pull subscriptions into the push ingress handler."""

    def __init__(
        self,
        *,
        bindings: Sequence[PullSubscriptionBinding],
        project: str,
        ingress: ProviderEventIngress,
        token_source: TokenSource | None = None,
        http_client: httpx.AsyncClient | None = None,
        max_messages: int = 10,
        pull_timeout_seconds: float = 35.0,
        min_backoff_seconds: float = 1.0,
        max_backoff_seconds: float = 30.0,
        release_pause_seconds: float = 1.0,
        sleep: AsyncSleep = asyncio.sleep,
    ) -> None:
        if not bindings:
            raise ValueError("provider pull ingress requires at least one subscription")
        if not project:
            raise ValueError("provider pull ingress requires a project id")
        if not 1 <= max_messages <= 100:
            raise ValueError("provider pull max messages is invalid")
        if not 0 < pull_timeout_seconds <= 120:
            raise ValueError("provider pull timeout is invalid")
        if not 0 < min_backoff_seconds <= max_backoff_seconds <= 60 or release_pause_seconds < 0:
            raise ValueError("provider pull backoff bounds are invalid")
        self._bindings = tuple(bindings)
        self._project = project
        self._ingress = ingress
        self._tokens = token_source or AdcTokenSource()
        self._http = http_client or httpx.AsyncClient()
        self._owns_http = http_client is None
        self._max_messages = max_messages
        self._pull_timeout_seconds = pull_timeout_seconds
        self._min_backoff_seconds = min_backoff_seconds
        self._max_backoff_seconds = max_backoff_seconds
        self._release_pause_seconds = release_pause_seconds
        self._sleep = sleep
        self._tasks: list[asyncio.Task[None]] = []
        self._quiet_filter = _QuietPubSubFilter()

    @property
    def running(self) -> bool:
        return bool(self._tasks) and any(not task.done() for task in self._tasks)

    async def start(self) -> None:
        if self._tasks:
            raise RuntimeError("provider pull ingress already started")
        logging.getLogger("httpx").addFilter(self._quiet_filter)
        self._tasks = [
            asyncio.create_task(
                self._run(binding),
                name=f"provider-pull-{binding.kind}",
            )
            for binding in self._bindings
        ]
        await asyncio.sleep(0)

    async def aclose(self) -> None:
        tasks, self._tasks = self._tasks, []
        for task in tasks:
            task.cancel()
        for task in tasks:
            with suppress(asyncio.CancelledError):
                await task
        logging.getLogger("httpx").removeFilter(self._quiet_filter)
        if self._owns_http:
            await self._http.aclose()

    async def _run(self, binding: PullSubscriptionBinding) -> None:
        backoff = self._min_backoff_seconds
        while True:
            await asyncio.sleep(0)
            try:
                messages = await self._pull(binding.subscription)
            except Exception:
                logger.warning(
                    "provider pull request failed for %s subscription; backing off %.1fs",
                    binding.kind,
                    backoff,
                )
                await self._sleep(backoff)
                backoff = min(backoff * 2, self._max_backoff_seconds)
                continue
            backoff = self._min_backoff_seconds
            delivered: list[str] = []
            released: list[str] = []
            for received in messages:
                ack_id = received.get("ackId")
                if not isinstance(ack_id, str) or not ack_id:
                    logger.debug(
                        "provider pull skipped entry without ackId on %s subscription",
                        binding.kind,
                    )
                    continue
                outcome = await self._handle(binding, received)
                if outcome == "delivered":
                    delivered.append(ack_id)
                elif outcome == "released":
                    released.append(ack_id)
            if delivered:
                await self._acknowledge(binding.subscription, delivered)
            if released:
                await self._release(binding.subscription, released)
                if not delivered and self._release_pause_seconds > 0:
                    await self._sleep(self._release_pause_seconds)

    async def _pull(self, subscription: str) -> list[dict[str, Any]]:
        token = await self._tokens.token()
        try:
            response = await self._http.post(
                f"{_PUBSUB_BASE_URL}/{subscription}:pull",
                json={"maxMessages": self._max_messages},
                headers=self._headers(token),
                timeout=self._pull_timeout_seconds,
            )
        except httpx.ReadTimeout:
            return []
        response.raise_for_status()
        decoded = response.json()
        raw = decoded.get("receivedMessages") if isinstance(decoded, dict) else None
        if not isinstance(raw, list):
            return []
        return [entry for entry in raw if isinstance(entry, dict)]

    async def _handle(
        self, binding: PullSubscriptionBinding, received: dict[str, Any]
    ) -> PullOutcome:
        message = received.get("message")
        if not isinstance(message, dict):
            logger.debug(
                "provider pull released entry without message body on %s subscription",
                binding.kind,
            )
            return "released"
        data = message.get("data")
        padded_message = (
            {**message, "data": _pad_base64(data)} if isinstance(data, str) else message
        )
        try:
            envelope = PubSubEnvelope.model_validate(
                {"message": padded_message, "subscription": binding.subscription}
            )
            event = decode_provider_event(envelope, binding.kind)
        except (ProviderIngressError, ValidationError):
            logger.debug(
                "provider pull released undecodable message on %s subscription",
                binding.kind,
            )
            return "released"
        try:
            disposition = await self._ingress.ingest(event)
        except ProviderIngressRetryableError as err:
            if err.reason in _RELEASED_RETRY_REASONS:
                logger.debug(
                    "provider pull released unowned/pending message on %s subscription",
                    binding.kind,
                )
                return "released"
            logger.warning(
                "provider pull ingest retryable failure on the %s subscription; leaving unacked",
                binding.kind,
            )
            return "failed"
        except Exception:
            logger.warning(
                "provider pull ingest failed on the %s subscription; leaving unacked for redelivery",
                binding.kind,
            )
            return "failed"
        if disposition == "released":
            logger.debug(
                "provider pull released unowned message on %s subscription",
                binding.kind,
            )
            return "released"
        return "delivered"

    async def _acknowledge(self, subscription: str, ack_ids: list[str]) -> None:
        try:
            token = await self._tokens.token()
            response = await self._http.post(
                f"{_PUBSUB_BASE_URL}/{subscription}:acknowledge",
                json={"ackIds": ack_ids},
                headers=self._headers(token),
                timeout=self._pull_timeout_seconds,
            )
            response.raise_for_status()
        except Exception:
            logger.warning("provider pull acknowledge failed; message(s) will redeliver")

    async def _release(self, subscription: str, ack_ids: list[str]) -> None:
        try:
            token = await self._tokens.token()
            response = await self._http.post(
                f"{_PUBSUB_BASE_URL}/{subscription}:modifyAckDeadline",
                json={"ackIds": ack_ids, "ackDeadlineSeconds": 0},
                headers=self._headers(token),
                timeout=10.0,
            )
            response.raise_for_status()
        except Exception:
            logger.warning("provider pull modifyAckDeadline failed; message(s) will redeliver")

    def _headers(self, token: str) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "x-goog-user-project": self._project,
        }


__all__ = ["ProviderPullIngress", "PullOutcome", "PullSubscriptionBinding"]
