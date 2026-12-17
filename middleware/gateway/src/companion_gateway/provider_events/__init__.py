"""Bounded provider event ingress contracts."""

from companion_gateway.provider_events.application import (
    ProviderEventApplication,
    ProviderIngressObservation,
)
from companion_gateway.provider_events.models import (
    DecodedProviderEvent,
    ProviderEventIngress,
    ProviderEventKind,
    ProviderIngressRetryableError,
)
from companion_gateway.provider_events.repository import (
    ProviderCorrelationConflict,
    ProviderCorrelationError,
    ProviderCorrelationPending,
    ProviderEventCommitResult,
    ProviderEventRepository,
    ProviderMessageCorrelation,
    RegisteredProviderBinding,
)

__all__ = [
    "ProviderEventApplication",
    "ProviderIngressObservation",
    "DecodedProviderEvent",
    "ProviderEventIngress",
    "ProviderEventKind",
    "ProviderIngressRetryableError",
    "ProviderCorrelationConflict",
    "ProviderCorrelationError",
    "ProviderCorrelationPending",
    "ProviderEventCommitResult",
    "ProviderEventRepository",
    "ProviderMessageCorrelation",
    "RegisteredProviderBinding",
]
