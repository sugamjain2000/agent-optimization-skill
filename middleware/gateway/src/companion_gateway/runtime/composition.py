"""One application-scoped persistence and service composition root.

Cloud clients remain lazy. In memory mode, every accepted service shares one
in-process document backend and broadcaster; hosted Firestore mode keeps the
same object graph while deferring ADC/client construction until actual use.
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import os
import secrets as _secrets_mod
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, TypeVar, cast
from urllib.parse import urlsplit

from companion_gateway.access.cookies import CookiePolicy, SessionCookieCodec
from companion_gateway.access.models import AccessSettings
from companion_gateway.access.repository import AccessRepository
from companion_gateway.access.service import AccessService
from companion_gateway.access.tenant import validate_tenant_isolation
from companion_gateway.calls.access_adapter import AccessCallAdapter
from companion_gateway.calls.deadline import CallDeadlineMonitor
from companion_gateway.calls.messages import PairedMessageRepository, PairedMessageService
from companion_gateway.calls.models import CallLifecycleSettings
from companion_gateway.calls.repository import CallLifecycleRepository
from companion_gateway.calls.service import CallLifecycleService
from companion_gateway.companion_tools.auth import CompanionToolAuthenticator
from companion_gateway.companion_tools.models import CompanionToolsConfiguration
from companion_gateway.companion_tools.repository import CompanionToolsRepository
from companion_gateway.companion_tools.service import CompanionToolService
from companion_gateway.config import ConsoleConfig, ProviderConfig, ProviderPullConfig, StorageConfig
from companion_gateway.cues.bundles import load_builtin_cue_bundles
from companion_gateway.cues.service import LiveCueService
from companion_gateway.demo_build.loader import (
    DemoBuildError,
    LoadedDemoBuild,
    cue_bundles_path,
    load_demo_build,
)
from companion_gateway.events.stream import CallEventBroadcaster
from companion_gateway.kit.authority import LifecycleKitAuthority, PresenterKitAuthority
from companion_gateway.kit.gate_completion import GateCompletion
from companion_gateway.kit.provider import DialogflowKitInquiryProvider
from companion_gateway.kit.repository import KitOperationRepository
from companion_gateway.kit.service import KitOperationService
from companion_gateway.media.lifecycle import MediaLifecycleCoordinator
from companion_gateway.media.registry import MediaSessionRegistry
from companion_gateway.media.service import MediaService
from companion_gateway.presenter.cookies import PresenterCookieCodec, PresenterCookiePolicy
from companion_gateway.presenter.messages import PresenterMessageRepository, PresenterMessageService
from companion_gateway.presenter.models import PresenterSettings
from companion_gateway.presenter.repository import PresenterRepository
from companion_gateway.presenter.service import PresenterAdmissionPort, PresenterService
from companion_gateway.provider.bidi_assist import BidiAssistManager, BidiClientFactory
from companion_gateway.provider.dialogflow import DialogflowClient, ProviderError
from companion_gateway.provider.lifecycle_adapter import DialogflowProviderLifecycleAdapter
from companion_gateway.provider_events.application import ProviderEventApplication
from companion_gateway.provider_events.bidi import BidiProviderEventAdapter
from companion_gateway.provider_events.models import ProviderEventKind
from companion_gateway.provider_events.normalizer import ProviderNormalizationConfiguration
from companion_gateway.provider_events.pull import ProviderPullIngress, PullSubscriptionBinding
from companion_gateway.provider_events.repository import ProviderEventRepository
from companion_gateway.runtime.documents import (
    Document,
    DocumentBackend,
    DocumentTransaction,
    GoogleFirestoreDocumentBackend,
    InMemoryDocumentBackend,
)
from companion_gateway.runtime.firestore_events import FirestoreEventRepository
from companion_gateway.runtime.lifecycle import RuntimeLifecycle
from companion_gateway.runtime.network_guard import describe_unsafe_public_endpoint
from companion_gateway.runtime.rate_limit import (
    OrdinaryMutationRateFence,
    OrdinaryRateLimits,
    SharedRateLimiter,
)
from companion_gateway.runtime.sqlite_documents import SqliteDocumentBackend
from companion_gateway.runtime.store import EventLog, EventRepository, InMemoryEventRepository
from companion_gateway.runtime.submission_lock import ConversationSubmissionLocks
from companion_gateway.telephony.bridge import PhoneMediaBridge
from companion_gateway.telephony.client import TwilioClient
from companion_gateway.telephony.config import TwilioSettings
from companion_gateway.telephony.repository import TelephonyRepository
from companion_gateway.telephony.service import PhoneService
from companion_gateway.uim.authority import bound_conversation_lookup
from companion_gateway.uim.notifier import UimNotifier, standby_conversation

FirestoreClientFactory = Callable[[str, str], Any]
ProviderClientFactory = Callable[[ProviderConfig], DialogflowClient]
T = TypeVar("T")

_log = logging.getLogger(__name__)


def _default_firestore_client(project: str, database: str) -> Any:
    """Construct the cloud client only after a durable backend operation."""

    from google.cloud import firestore

    return firestore.Client(project=project, database=database)


def _default_provider_client(configuration: ProviderConfig) -> DialogflowClient:
    """Construct one app-owned client only for a complete paired runtime."""

    return DialogflowClient(
        configuration.project,
        configuration.location,
        configuration.conversation_profile_id,
        ingest_metadata_on_setup=True,
    )


class RuntimeCompositionError(RuntimeError):
    """A requested runtime cannot be assembled without weakening a boundary."""


def _resolve_pull_bindings(
    provider_pull: ProviderPullConfig,
    override: tuple[str, ...] | None,
) -> tuple[PullSubscriptionBinding, ...]:
    """Parse the effective, already-format-validated pull subscription list.

    An env override replaces the checked-in list outright, and is put through
    the identical field validator so a malformed or duplicate entry fails the
    same way regardless of which source supplied it.
    """

    if override is None:
        entries = provider_pull.subscriptions
    else:
        try:
            entries = ProviderPullConfig(subscriptions=override).subscriptions
        except ValueError as error:
            raise RuntimeCompositionError("provider pull subscription configuration is invalid") from error
    bindings: list[PullSubscriptionBinding] = []
    for entry in entries:
        kind, _, subscription = entry.partition(":")
        bindings.append(
            PullSubscriptionBinding(subscription=subscription, kind=cast(ProviderEventKind, kind))
        )
    return tuple(bindings)


@dataclass(frozen=True, slots=True)
class RuntimeSecrets:
    """Environment/injection-only material excluded from checked-in config."""

    session_signing_key: bytes | None = field(default=None, repr=False)
    provider_pull_subscriptions: tuple[str, ...] | None = field(default=None, repr=False)
    companion_tools_audience: str | None = field(default=None, repr=False)
    companion_tools_service_account_email: str | None = field(default=None, repr=False)

    @classmethod
    def from_environment(cls) -> RuntimeSecrets:
        signing_key = os.environ.get("CONSOLE_SESSION_SIGNING_KEY")
        pull_subscriptions = os.environ.get("CONSOLE_PROVIDER_PULL_SUBSCRIPTIONS")
        return cls(
            session_signing_key=signing_key.encode("utf-8") if signing_key else None,
            provider_pull_subscriptions=(
                tuple(entry.strip() for entry in pull_subscriptions.split(",") if entry.strip())
                if pull_subscriptions is not None
                else None
            ),
            companion_tools_audience=os.environ.get("CONSOLE_COMPANION_TOOLS_AUDIENCE"),
            companion_tools_service_account_email=os.environ.get(
                "CONSOLE_COMPANION_TOOLS_SERVICE_ACCOUNT_EMAIL"
            ),
        )


class LazyDocumentBackend:
    """Thread-safe Firestore adapter that performs no work during composition."""

    def __init__(
        self,
        storage: StorageConfig,
        *,
        firestore_client_factory: FirestoreClientFactory | None = None,
    ) -> None:
        if storage.mode != "firestore":
            raise ValueError("lazy backend requires firestore storage mode")
        self._storage = storage
        self._client_factory = firestore_client_factory
        self._backend: DocumentBackend | None = None
        self._lock = threading.Lock()

    def get(self, path: str) -> Document | None:
        return self._resolve().get(path)

    def list_collection(self, path: str, *, limit: int) -> list[Document]:
        return self._resolve().list_collection(path, limit=limit)

    def set(self, path: str, value: Document, *, merge: bool = False) -> None:
        self._resolve().set(path, value, merge=merge)

    def delete(self, path: str) -> None:
        self._resolve().delete(path)

    def run_transaction(self, operation: Callable[[DocumentTransaction], T]) -> T:
        return self._resolve().run_transaction(operation)

    def _resolve(self) -> DocumentBackend:
        if self._backend is not None:
            return self._backend
        with self._lock:
            if self._backend is None:
                factory = self._client_factory or _default_firestore_client
                client = factory(
                    self._storage.firestore_project,
                    self._storage.firestore_database,
                )
                self._backend = GoogleFirestoreDocumentBackend(client=client)
        return self._backend


class EventLogFactory:
    """Create event logs against one app-scoped broadcaster and backend."""

    def __init__(
        self,
        storage: StorageConfig,
        *,
        document_backend: DocumentBackend | None = None,
        firestore_client_factory: FirestoreClientFactory | None = None,
        broadcaster: CallEventBroadcaster | None = None,
        document_events: bool = False,
    ) -> None:
        if document_backend is not None and firestore_client_factory is not None:
            raise ValueError("provide a document backend or client factory, not both")
        self._storage = storage
        self._document_events = document_events
        if document_backend is not None:
            self._document_backend = document_backend
        elif storage.mode == "memory":
            self._document_backend = InMemoryDocumentBackend()
        elif storage.mode == "sqlite":
            self._document_backend = SqliteDocumentBackend(storage.sqlite_path)
        else:
            self._document_backend = LazyDocumentBackend(
                storage,
                firestore_client_factory=firestore_client_factory,
            )
        self._broadcaster = broadcaster or CallEventBroadcaster()
        self._memory_lock = threading.Lock()
        self._memory_repositories: dict[str, InMemoryEventRepository] = {}

    @property
    def document_backend(self) -> DocumentBackend:
        return self._document_backend

    @property
    def broadcaster(self) -> CallEventBroadcaster:
        return self._broadcaster

    def __call__(self, conversation_id: str) -> EventLog:
        repository: EventRepository
        if self._storage.mode == "memory" and not self._document_events:
            with self._memory_lock:
                repository = self._memory_repositories.setdefault(
                    conversation_id, InMemoryEventRepository(conversation_id)
                )
        else:
            backend = (
                self._document_backend._resolve()
                if isinstance(self._document_backend, LazyDocumentBackend)
                else self._document_backend
            )
            repository = FirestoreEventRepository(
                backend,
                namespace=self._storage.namespace,
                conversation_id=conversation_id,
            )
        return EventLog(
            conversation_id,
            repository=repository,
            broadcaster=self._broadcaster,
        )


@dataclass(frozen=True, slots=True)
class AppRuntime:
    """The sole application-owned service graph."""

    document_backend: DocumentBackend
    broadcaster: CallEventBroadcaster
    event_log_factory: EventLogFactory
    lifecycle: RuntimeLifecycle
    package: LoadedDemoBuild
    rate_fence: OrdinaryMutationRateFence | None = None
    deadline_monitor: CallDeadlineMonitor | None = None
    access_repository: AccessRepository | None = None
    access_service: AccessService | None = None
    access_adapter: AccessCallAdapter | None = None
    call_repository: CallLifecycleRepository | None = None
    call_service: CallLifecycleService | None = None
    provider_client: DialogflowClient | None = None
    provider_lifecycle: DialogflowProviderLifecycleAdapter | None = None
    provider_repository: ProviderEventRepository | None = None
    provider_application: ProviderEventApplication | None = None
    provider_bidi_events: BidiProviderEventAdapter | None = None
    bidi_assist: BidiAssistManager | None = None
    provider_pull_ingress: ProviderPullIngress | None = None
    uim_notifier: UimNotifier | None = None
    uim_conversation_profile: str | None = field(default=None, repr=False)
    kit_authority: LifecycleKitAuthority | None = None
    kit_repository: KitOperationRepository | None = None
    kit_provider: DialogflowKitInquiryProvider | None = None
    kit_service: KitOperationService | None = None
    presenter_kit_authority: PresenterKitAuthority | None = None
    presenter_kit_service: KitOperationService | None = None
    message_repository: PairedMessageRepository | None = None
    message_service: PairedMessageService | None = None
    media_registry: MediaSessionRegistry | None = None
    media_lifecycle: MediaLifecycleCoordinator | None = None
    media_service: MediaService | None = None
    presenter_repository: PresenterRepository | None = None
    presenter_service: PresenterService | None = None
    presenter_message_repository: PresenterMessageRepository | None = None
    presenter_message_service: PresenterMessageService | None = None
    submission_locks: ConversationSubmissionLocks | None = None
    companion_tools_configuration: CompanionToolsConfiguration | None = None
    companion_tools_authenticator: CompanionToolAuthenticator | None = None
    companion_tools_repository: CompanionToolsRepository | None = None
    companion_tools_service: CompanionToolService | None = None
    telephony_settings: TwilioSettings | None = None
    telephony_repository: TelephonyRepository | None = None
    telephony_service: PhoneService | None = None
    telephony_bridge: PhoneMediaBridge | None = None
    cue_service: LiveCueService | None = None

    @property
    def paired_ready(self) -> bool:
        fence = self.rate_fence
        access = self.access_service
        calls = self.call_service
        return (
            fence is not None
            and access is not None
            and calls is not None
            and fence.backend is self.document_backend
            and access.rate_fence is fence
            and calls.rate_fence is fence
        )

    @property
    def live_voice_ready(self) -> bool:
        registry = self.media_registry
        lifecycle = self.media_lifecycle
        service = self.media_service
        call_service = self.call_service
        bidi_events = self.provider_bidi_events
        return (
            registry is not None
            and lifecycle is not None
            and service is not None
            and bidi_events is not None
            and call_service is not None
            and type(lifecycle) is MediaLifecycleCoordinator
            and lifecycle.registry is registry
            and call_service.media_lifecycle is lifecycle
            and service.registry is registry
            and service.lifecycle is lifecycle
            and lifecycle.runtime is service
            and service.call_service is call_service
            and service.provider_events is bidi_events
            and bidi_events.application is self.provider_application
            and self.paired_ready
        )

    @property
    def provider_pull_ready(self) -> bool:
        return self.provider_application is not None and self.provider_pull_ingress is not None

    @property
    def uim_ready(self) -> bool:
        """The notifier is composed AND wired as the ingress relay tail."""

        notifier = self.uim_notifier
        application = self.provider_application
        return (
            notifier is not None
            and self.uim_conversation_profile is not None
            and application is not None
            and application._notifier is notifier
            and self.paired_ready
        )

    @property
    def telephony_ready(self) -> bool:
        """The phone leg is composed and shares the lifecycle service graph."""

        service = self.telephony_service
        bridge = self.telephony_bridge
        repository = self.telephony_repository
        call_service = self.call_service
        presenter_service = self.presenter_service
        return (
            self.telephony_settings is not None
            and service is not None
            and bridge is not None
            and repository is not None
            and call_service is not None
            and presenter_service is not None
            and repository.backend is self.document_backend
            and service._calls is call_service
            and service._repository is repository
            and bridge._call_service is call_service
            and bridge._repository is repository
            and self.provider_bidi_events is not None
            and bridge._provider_events is self.provider_bidi_events
        )

    @property
    def companion_tools_ready(self) -> bool:
        service = self.companion_tools_service
        configuration = self.companion_tools_configuration
        authenticator = self.companion_tools_authenticator
        repository = self.companion_tools_repository
        if service is None or configuration is None or authenticator is None or repository is None:
            return False
        return (
            self.paired_ready
            and authenticator.configuration == configuration
            and service.repository is repository
            and repository is not None
        )

    @property
    def presenter_ready(self) -> bool:
        repository = self.presenter_repository
        service = self.presenter_service
        access = self.access_service
        calls = self.call_service
        if repository is None or service is None or access is None or calls is None:
            return False
        presenter = service.settings
        paired = access.settings
        return (
            type(repository) is PresenterRepository
            and type(service) is PresenterService
            and type(service.cookie_codec) is PresenterCookieCodec
            and type(service.cookie_policy) is PresenterCookiePolicy
            and repository.backend is self.document_backend
            and service.repository is repository
            and service.rate_fence is self.rate_fence
            and calls.presenter_repository is repository
            and repository.root_path == f"namespaces/{presenter.namespace}"
            and presenter.namespace == paired.namespace == calls.settings.namespace
            and presenter.tenant_slug == paired.tenant_slug
            and presenter.room_slug == paired.room_slug == calls.settings.room_slug
            and presenter.room_generation == paired.room_generation == calls.settings.room_generation
            and presenter.runtime_revision == paired.runtime_revision
        )

    @property
    def live_text_ready(self) -> bool:
        client = self.provider_client
        lifecycle = self.provider_lifecycle
        provider_repository = self.provider_repository
        provider_application = self.provider_application
        call_service = self.call_service
        kit_authority = self.kit_authority
        kit_repository = self.kit_repository
        kit_provider = self.kit_provider
        kit_service = self.kit_service
        message_repository = self.message_repository
        message_service = self.message_service
        if (
            client is None
            or lifecycle is None
            or provider_repository is None
            or provider_application is None
            or call_service is None
            or kit_authority is None
            or kit_repository is None
            or kit_provider is None
            or kit_service is None
            or message_repository is None
            or message_service is None
        ):
            return False
        return (
            type(lifecycle) is DialogflowProviderLifecycleAdapter
            and lifecycle._client is client
            and lifecycle._bindings is provider_repository
            and call_service.provider_lifecycle is lifecycle
            and provider_application._repository is provider_repository
            and provider_application._publisher is self.broadcaster
            and type(kit_authority) is LifecycleKitAuthority
            and kit_authority._service is call_service
            and kit_repository._backend is self.document_backend
            and provider_repository._kit_events is kit_repository
            and type(kit_provider) is DialogflowKitInquiryProvider
            and kit_provider._client is client
            and kit_provider._bindings is provider_repository
            and type(kit_service) is KitOperationService
            and kit_service._authority is kit_authority
            and kit_service._repository is kit_repository
            and kit_service._correlations is provider_repository
            and kit_service._provider is kit_provider
            and kit_service._publisher is self.broadcaster
            and kit_service._rate_fence is self.rate_fence
            and type(message_repository) is PairedMessageRepository
            and message_repository._backend is self.document_backend
            and message_repository._calls is call_service.repository
            and type(message_service) is PairedMessageService
            and message_service.authority is call_service
            and message_service.repository is message_repository
            and message_service.provider is lifecycle
            and message_service.publisher is self.broadcaster
            and message_service.rate_fence is self.rate_fence
            and self.submission_locks is not None
            and call_service.submission_locks is self.submission_locks
            and kit_service.submission_locks is self.submission_locks
            and message_service.submission_locks is self.submission_locks
        )

    @property
    def presenter_text_ready(self) -> bool:
        repository = self.presenter_message_repository
        service = self.presenter_message_service
        presenter_repository = self.presenter_repository
        presenter_service = self.presenter_service
        call_repository = self.call_repository
        call_service = self.call_service
        provider = self.provider_lifecycle
        if (
            repository is None
            or service is None
            or presenter_repository is None
            or presenter_service is None
            or call_repository is None
            or call_service is None
            or provider is None
            or not self.presenter_ready
            or not self.live_text_ready
        ):
            return False
        return (
            type(repository) is PresenterMessageRepository
            and repository._backend is self.document_backend
            and repository._calls is call_repository
            and call_repository is call_service.repository
            and repository._presenters is presenter_repository
            and repository._namespace == presenter_service.settings.namespace
            and presenter_repository.root_path == f"namespaces/{repository._namespace}"
            and type(service) is PresenterMessageService
            and service.repository is repository
            and service.provider is provider
            and service.publisher is self.broadcaster
            and service.rate_fence is self.rate_fence
            and service.submission_locks is self.submission_locks
            and call_service.submission_locks is self.submission_locks
        )

    @property
    def presenter_kit_ready(self) -> bool:
        authority = self.presenter_kit_authority
        service = self.presenter_kit_service
        repository = self.kit_repository
        correlations = self.provider_repository
        provider = self.kit_provider
        presenter_service = self.presenter_service
        call_service = self.call_service
        paired_service = self.kit_service
        if (
            authority is None
            or service is None
            or repository is None
            or correlations is None
            or provider is None
            or presenter_service is None
            or call_service is None
            or paired_service is None
            or not self.presenter_text_ready
        ):
            return False
        return (
            type(authority) is PresenterKitAuthority
            and authority._presenter_service is presenter_service
            and authority._call_service is call_service
            and type(service) is KitOperationService
            and service is not paired_service
            and service._authority is authority
            and service._repository is repository
            and service._correlations is correlations
            and service._provider is provider
            and service._publisher is self.broadcaster
            and service._rate_fence is self.rate_fence
            and service.submission_locks is self.submission_locks
        )

    @property
    def presenter_voice_ready(self) -> bool:
        """Expose voice only for the exact shared presenter/media graph."""

        presenter_repository = self.presenter_repository
        presenter_service = self.presenter_service
        call_repository = self.call_repository
        call_service = self.call_service
        media_service = self.media_service
        lifecycle = self.media_lifecycle
        registry = self.media_registry
        provider_client = self.provider_client
        provider_lifecycle = self.provider_lifecycle
        provider_repository = self.provider_repository
        provider_application = self.provider_application
        provider_bidi_events = self.provider_bidi_events
        if (
            presenter_repository is None
            or presenter_service is None
            or call_repository is None
            or call_service is None
            or media_service is None
            or lifecycle is None
            or registry is None
            or provider_client is None
            or provider_lifecycle is None
            or provider_repository is None
            or provider_application is None
            or provider_bidi_events is None
            or not self.presenter_ready
            or not self.live_voice_ready
        ):
            return False
        return (
            type(presenter_repository) is PresenterRepository
            and type(presenter_service) is PresenterService
            and type(call_repository) is CallLifecycleRepository
            and type(call_service) is CallLifecycleService
            and type(media_service) is MediaService
            and presenter_repository.backend is self.document_backend
            and call_repository.backend is self.document_backend
            and call_service.repository is call_repository
            and call_service.presenter_repository is presenter_repository
            and media_service.call_service is call_service
            and media_service.registry is registry
            and media_service.lifecycle is lifecycle
            and lifecycle.registry is registry
            and lifecycle.runtime is media_service
            and call_service.media_lifecycle is lifecycle
            and type(provider_lifecycle) is DialogflowProviderLifecycleAdapter
            and provider_lifecycle._client is provider_client
            and provider_lifecycle._bindings is provider_repository
            and provider_application._repository is provider_repository
            and provider_application._publisher is self.broadcaster
            and type(provider_bidi_events) is BidiProviderEventAdapter
            and media_service.provider_events is provider_bidi_events
            and provider_bidi_events.application is provider_application
            and presenter_service.settings.namespace == call_service.settings.namespace
            and presenter_service.settings.room_slug == call_service.settings.room_slug
            and presenter_service.settings.room_generation == call_service.settings.room_generation
        )


def compose_runtime(
    config: ConsoleConfig,
    *,
    secrets: RuntimeSecrets | None = None,
    document_backend: DocumentBackend | None = None,
    firestore_client_factory: FirestoreClientFactory | None = None,
    provider_client: DialogflowClient | None = None,
    provider_client_factory: ProviderClientFactory | None = None,
    bidi_client_factory: BidiClientFactory | None = None,
    presenter_admission: PresenterAdmissionPort | None = None,
    companion_tool_authenticator: CompanionToolAuthenticator | None = None,
    twilio_settings: TwilioSettings | None = None,
) -> AppRuntime:
    """Build the exact accepted graph or reject partial deployment intent."""

    validate_tenant_isolation(config)

    try:
        package = load_demo_build()
    except DemoBuildError as error:
        raise RuntimeCompositionError(str(error)) from error

    runtime_secrets = secrets or RuntimeSecrets.from_environment()
    companion_tools_values = (
        runtime_secrets.companion_tools_audience,
        runtime_secrets.companion_tools_service_account_email,
    )
    if (companion_tools_values[0] is None) != (companion_tools_values[1] is None):
        raise RuntimeCompositionError("companion tools identity is incomplete")
    if config.companion_tools.enabled and not config.paired.enabled:
        raise RuntimeCompositionError("companion tools require the paired runtime")
    if config.companion_tools.enabled and companion_tools_values[0] is None:
        raise RuntimeCompositionError("companion tools require an audience and service account email")
    if (
        config.companion_tools.enabled
        and config.storage.mode != "memory"
        and companion_tools_values[0] is not None
    ):
        unsafe_reason = describe_unsafe_public_endpoint(companion_tools_values[0])
        if unsafe_reason is not None:
            raise RuntimeCompositionError(
                f"companion tools audience {companion_tools_values[0]!r} is unsafe for a deployed profile: {unsafe_reason}"
            )
    pull_bindings = _resolve_pull_bindings(config.provider_pull, runtime_secrets.provider_pull_subscriptions)
    if pull_bindings and not config.paired.enabled:
        raise RuntimeCompositionError("provider pull subscriptions require the paired runtime")
    if pull_bindings and not config.features.text:
        raise RuntimeCompositionError("provider pull subscriptions require paired text")
    if pull_bindings and not config.provider.configured:
        raise RuntimeCompositionError("provider pull subscriptions require a configured provider")
    if pull_bindings:
        foreign = next(
            (
                binding.subscription
                for binding in pull_bindings
                if binding.subscription.split("/")[1] != config.provider.project
            ),
            None,
        )
        if foreign is not None:
            raise RuntimeCompositionError(
                f"provider pull subscription belongs to a different project than the provider: {foreign}"
            )
    if config.uim.enabled and not config.paired.enabled:
        raise RuntimeCompositionError("the UIM connector requires the paired runtime")
    if config.uim.enabled and not config.features.text:
        raise RuntimeCompositionError("the UIM connector requires paired text")
    if config.uim.enabled and not config.provider.configured:
        raise RuntimeCompositionError("the UIM connector requires a configured provider")
    if provider_client is not None and provider_client_factory is not None:
        raise RuntimeCompositionError("provide one provider client or client factory")
    provider_intent = bool(config.provider.project or config.provider.conversation_profile_id)
    if config.paired.enabled and config.features.text and provider_intent and not config.provider.configured:
        raise RuntimeCompositionError("provider runtime configuration is incomplete")
    if provider_client is not None and (
        not config.paired.enabled or not config.features.text or not config.provider.configured
    ):
        raise RuntimeCompositionError("provider client requires an enabled paired text runtime")
    if config.presenter.enabled and not config.paired.enabled:
        raise RuntimeCompositionError("presenter runtime requires the paired runtime")
    if config.presenter.enabled and presenter_admission is None:
        raise RuntimeCompositionError("presenter runtime requires protected admission")
    if not config.presenter.enabled and presenter_admission is not None:
        raise RuntimeCompositionError("presenter admission was provided while the runtime is disabled")
    if presenter_admission is not None and not callable(
        getattr(presenter_admission, "require_admitted", None)
    ):
        raise RuntimeCompositionError("presenter admission adapter is invalid")
    if config.telephony.enabled and not config.presenter.enabled:
        raise RuntimeCompositionError("telephony requires the presenter runtime")
    if config.telephony.enabled and not config.features.voice:
        raise RuntimeCompositionError("telephony requires voice media")
    if twilio_settings is not None and not config.telephony.enabled:
        raise RuntimeCompositionError("twilio settings were provided while telephony is disabled")

    broadcaster = CallEventBroadcaster()
    lifecycle = RuntimeLifecycle()
    event_log_factory = EventLogFactory(
        config.storage,
        document_backend=document_backend,
        firestore_client_factory=firestore_client_factory,
        broadcaster=broadcaster,
        document_events=config.paired.enabled,
    )
    backend = event_log_factory.document_backend

    # Cue bundles are build fixtures: [cues] library names a directory of
    # *.yaml storyboards inside the current build, loaded like the replay
    # library. Unset falls back to the gateway package's bundled examples.
    cue_library_dir = cue_bundles_path(library=config.cues.library) if config.cues.library else None
    if cue_library_dir is not None and not cue_library_dir.is_dir():
        raise RuntimeCompositionError(
            f"[cues] library names {cue_library_dir}, which does not exist"
        )
    try:
        cue_bundles = load_builtin_cue_bundles(cue_library_dir)
    except ValueError as error:
        raise RuntimeCompositionError(str(error)) from error
    if cue_library_dir is not None and not cue_bundles:
        raise RuntimeCompositionError(
            f"[cues] library names {cue_library_dir}, which loads no usable bundles"
        )
    if config.cues.default_bundle is not None and config.cues.default_bundle not in cue_bundles:
        raise RuntimeCompositionError(
            f"[cues] default_bundle names {config.cues.default_bundle}, "
            "which is not a loaded bundle"
        )

    if not config.paired.enabled:
        cue_service = LiveCueService(
            event_log_factory=event_log_factory,
            bundles=cue_bundles,
            default_bundle=config.cues.default_bundle,
        )
        broadcaster.add_listener(cue_service.on_published_record)
        return AppRuntime(
            document_backend=backend,
            broadcaster=broadcaster,
            event_log_factory=event_log_factory,
            lifecycle=lifecycle,
            package=package,
            cue_service=cue_service,
        )

    signing_key = runtime_secrets.session_signing_key
    if signing_key is None and config.paired.cookie_mode == "loopback" and config.storage.mode == "memory":
        # Loopback cookies die with the process and memory storage resets every
        # session on restart, so a per-process key protects nothing durable.
        # Hosted mode and durable storage still fail closed without the env.
        signing_key = _secrets_mod.token_bytes(32)
        _log.warning(
            "paired runtime: no CONSOLE_SESSION_SIGNING_KEY; generated an "
            "ephemeral key (loopback + memory storage — sessions reset on restart)"
        )
    if signing_key is None or len(signing_key) < 32:
        raise RuntimeCompositionError("paired runtime requires a 256-bit session signing key")

    rate_hmac_key = hmac.new(
        signing_key,
        b"ordinary-mutation-rate-v1",
        hashlib.sha256,
    ).digest()
    rate_fence = OrdinaryMutationRateFence(
        SharedRateLimiter(
            backend,
            namespace=config.storage.namespace,
            hmac_key=rate_hmac_key,
        ),
        limits=OrdinaryRateLimits(
            new_sessions_per_ten_minutes=config.limits.new_sessions_per_ten_minutes,
            new_sessions_burst_per_minute=config.limits.new_sessions_burst_per_minute,
            lifecycle_per_minute=config.limits.lifecycle_per_minute,
            messages_per_minute=config.limits.messages_per_minute,
            messages_burst_per_ten_seconds=config.limits.messages_burst_per_ten_seconds,
            companion_per_minute=config.limits.companion_per_minute,
            feedback_per_minute=config.limits.feedback_per_minute,
        ),
    )

    paired = config.paired
    origin = urlsplit(config.server.allowed_origin)
    is_loopback_origin = (
        origin.scheme == "http"
        and origin.hostname in {"127.0.0.1", "localhost", "::1"}
        and origin.username is None
        and origin.password is None
        and origin.path in {"", "/"}
        and not origin.query
        and not origin.fragment
    )
    is_hosted_origin = (
        origin.scheme == "https"
        and origin.hostname not in {None, "127.0.0.1", "localhost", "::1"}
        and origin.username is None
        and origin.password is None
        and origin.path in {"", "/"}
        and not origin.query
        and not origin.fragment
    )
    if (paired.cookie_mode == "loopback" and not is_loopback_origin) or (
        paired.cookie_mode == "hosted" and not is_hosted_origin
    ):
        raise RuntimeCompositionError("cookie mode does not match the configured origin")
    try:
        access_settings = AccessSettings(
            namespace=config.storage.namespace,
            tenant_slug=paired.tenant_slug,
            room_slug=paired.room_slug,
            runtime_revision=paired.runtime_revision,
            room_generation=paired.room_generation,
        )
        cookie_policy = (
            CookiePolicy(secure=True)
            if paired.cookie_mode == "hosted"
            else CookiePolicy(secure=False, allow_insecure_loopback=True)
        )
        access_repository = AccessRepository(backend, namespace=config.storage.namespace)
        access_service = AccessService(
            settings=access_settings,
            repository=access_repository,
            cookie_codec=SessionCookieCodec(signing_key),
            cookie_policy=cookie_policy,
            rate_fence=rate_fence,
        )
        access_adapter = AccessCallAdapter(access_service)
        call_repository = CallLifecycleRepository(backend, namespace=config.storage.namespace)
    except ValueError as error:
        raise RuntimeCompositionError("paired runtime configuration is invalid") from error

    presenter_repository: PresenterRepository | None = None
    presenter_service: PresenterService | None = None
    if config.presenter.enabled:
        assert presenter_admission is not None
        try:
            presenter_repository = PresenterRepository(
                backend,
                namespace=config.storage.namespace,
            )
            presenter_policy = (
                PresenterCookiePolicy(secure=True)
                if paired.cookie_mode == "hosted"
                else PresenterCookiePolicy(secure=False, allow_insecure_loopback=True)
            )
            presenter_service = PresenterService(
                settings=PresenterSettings(
                    namespace=config.storage.namespace,
                    tenant_slug=paired.tenant_slug,
                    room_slug=paired.room_slug,
                    runtime_revision=paired.runtime_revision,
                    room_generation=paired.room_generation,
                ),
                repository=presenter_repository,
                cookie_codec=PresenterCookieCodec(signing_key),
                cookie_policy=presenter_policy,
                admission=presenter_admission,
                rate_fence=rate_fence,
            )
        except ValueError as error:
            raise RuntimeCompositionError("presenter runtime configuration is invalid") from error

    live_client: DialogflowClient | None = None
    provider_lifecycle: DialogflowProviderLifecycleAdapter | None = None
    provider_repository: ProviderEventRepository | None = None
    provider_application: ProviderEventApplication | None = None
    uim_notifier: UimNotifier | None = None
    uim_conversation_profile: str | None = None
    kit_repository: KitOperationRepository | None = None
    media_registry = (
        MediaSessionRegistry(
            max_pending_handshakes=config.limits.max_pending_media_handshakes,
        )
        if config.features.voice
        else None
    )
    media_lifecycle = (
        MediaLifecycleCoordinator(registry=media_registry) if media_registry is not None else None
    )
    if config.features.text and config.provider.configured:
        try:
            kit_repository = KitOperationRepository(
                backend,
                namespace=config.storage.namespace,
            )
            provider_repository = ProviderEventRepository(
                backend,
                namespace=config.storage.namespace,
                project_id=config.provider.project,
                location_id=config.provider.location,
                kit_events=kit_repository,
            )
            live_client = provider_client or (provider_client_factory or _default_provider_client)(
                config.provider
            )
            expected_profile = (
                f"projects/{config.provider.project}/locations/{config.provider.location}/"
                f"conversationProfiles/{config.provider.conversation_profile_id}"
            )
            if live_client.conversation_profile_name != expected_profile:
                raise RuntimeCompositionError("provider client configuration mismatch")
            provider_lifecycle = DialogflowProviderLifecycleAdapter(
                client=live_client,
                bindings=provider_repository,
            )
            if config.uim.enabled:
                # The join-token secret derives from the session signing key
                # so no second secret crosses the deployment boundary.
                uim_conversation_profile = expected_profile
                uim_notifier = UimNotifier(
                    secret=hmac.new(
                        signing_key,
                        b"uim-notifier-token-v1",
                        hashlib.sha256,
                    ).hexdigest(),
                    binding_lookup=bound_conversation_lookup(call_repository),
                    standby=standby_conversation(expected_profile),
                )
        except RuntimeCompositionError:
            raise
        except (ProviderError, ValueError) as error:
            raise RuntimeCompositionError("provider runtime configuration is invalid") from error

    cue_service = LiveCueService(
        event_log_factory=event_log_factory,
        uim_notifier=uim_notifier,
        uim_binding_lookup=bound_conversation_lookup(call_repository),
        call_lookup=lambda: (
            call.id
            if (call := call_repository.current_call()) is not None
            else None
        ),
        bundles=cue_bundles,
        default_bundle=config.cues.default_bundle,
    )
    broadcaster.add_listener(cue_service.on_published_record)

    if config.features.text and config.provider.configured and provider_repository is not None:
        provider_application = ProviderEventApplication(
            repository=provider_repository,
            normalization_configuration=ProviderNormalizationConfiguration(
                project_id=config.provider.project,
                location=config.provider.location,
                reviewable_tool_parameters=config.provider.reviewable_tool_parameters,
                known_tool_outcomes=config.provider.known_tool_outcomes,
            ),
            publisher=broadcaster,
            pending_delivery_has_live_authority=(
                call_repository.has_nonterminal_current_call if config.storage.mode == "memory" else None
            ),
            notifier=uim_notifier,
            cue_service=cue_service,
            active_workflows_lookup=(
                lambda conversation_name: (
                    companion_tools_service.active_workflow_guidances(conversation_name)
                    if companion_tools_service is not None
                    else []
                )
            ),
        )

    submission_locks: ConversationSubmissionLocks | None = None
    if live_client is not None and provider_repository is not None:
        submission_locks = ConversationSubmissionLocks()

    try:
        call_service = CallLifecycleService(
            settings=CallLifecycleSettings(
                namespace=config.storage.namespace,
                room_slug=paired.room_slug,
                room_generation=paired.room_generation,
                max_call_seconds=config.limits.max_call_seconds,
                offer_lifetime_seconds=config.limits.offer_lifetime_seconds,
            ),
            repository=call_repository,
            access_authority=access_adapter,
            pair_binding=access_adapter,
            provider_lifecycle=provider_lifecycle,
            media_lifecycle=media_lifecycle,
            presenter_repository=presenter_repository,
            new_call_admission=lifecycle,
            rate_fence=rate_fence,
            submission_locks=submission_locks,
        )
    except ValueError as error:
        raise RuntimeCompositionError("paired runtime configuration is invalid") from error
    deadline_monitor = CallDeadlineMonitor(service=call_service, lifecycle=lifecycle)

    kit_authority: LifecycleKitAuthority | None = None
    kit_provider: DialogflowKitInquiryProvider | None = None
    kit_service: KitOperationService | None = None
    message_repository: PairedMessageRepository | None = None
    message_service: PairedMessageService | None = None
    presenter_message_repository: PresenterMessageRepository | None = None
    presenter_message_service: PresenterMessageService | None = None
    presenter_kit_authority: PresenterKitAuthority | None = None
    presenter_kit_service: KitOperationService | None = None
    if live_client is not None and provider_repository is not None:
        kit_authority = LifecycleKitAuthority(call_service)

        assert kit_repository is not None
        kit_provider = DialogflowKitInquiryProvider(
            client=live_client,
            bindings=provider_repository,
        )
        kit_service = KitOperationService(
            authority=kit_authority,
            repository=kit_repository,
            correlations=provider_repository,
            provider=kit_provider,
            publisher=broadcaster,
            max_turn_chars=config.limits.max_turn_chars,
            rate_fence=rate_fence,
            reviewable_tool_parameters=config.provider.reviewable_tool_parameters,
            submission_locks=submission_locks,
            cue_service=cue_service,
        )
        if provider_lifecycle is None:
            raise RuntimeCompositionError("provider lifecycle is unavailable")
        message_repository = PairedMessageRepository(
            backend,
            namespace=config.storage.namespace,
            calls=call_repository,
        )
        message_service = PairedMessageService(
            authority=call_service,
            repository=message_repository,
            provider=provider_lifecycle,
            publisher=broadcaster,
            max_turn_chars=config.limits.max_turn_chars,
            rate_fence=rate_fence,
            submission_locks=submission_locks,
        )
        if presenter_repository is not None:
            presenter_message_repository = PresenterMessageRepository(
                backend,
                namespace=config.storage.namespace,
                calls=call_repository,
                presenters=presenter_repository,
            )
            presenter_message_service = PresenterMessageService(
                repository=presenter_message_repository,
                provider=provider_lifecycle,
                publisher=broadcaster,
                max_turn_chars=config.limits.max_turn_chars,
                authority=call_service,
                rate_fence=rate_fence,
                submission_locks=submission_locks,
            )
            assert presenter_service is not None
            presenter_kit_authority = PresenterKitAuthority(
                presenter_service,
                call_service,
            )
            presenter_kit_service = KitOperationService(
                authority=presenter_kit_authority,
                repository=kit_repository,
                correlations=provider_repository,
                provider=kit_provider,
                publisher=broadcaster,
                max_turn_chars=config.limits.max_turn_chars,
                rate_fence=rate_fence,
                reviewable_tool_parameters=config.provider.reviewable_tool_parameters,
                submission_locks=submission_locks,
                cue_service=cue_service,
            )

    provider_pull_ingress: ProviderPullIngress | None = None
    if pull_bindings:
        if provider_application is None:
            raise RuntimeCompositionError("provider pull subscriptions require the provider application")
        provider_pull_ingress = ProviderPullIngress(
            bindings=pull_bindings,
            project=config.provider.project,
            ingress=provider_application,
        )

    companion_tools_configuration: CompanionToolsConfiguration | None = None
    companion_tools_authenticator: CompanionToolAuthenticator | None = None
    companion_tools_repository: CompanionToolsRepository | None = None
    companion_tools_service: CompanionToolService | None = None
    if config.companion_tools.enabled:
        if companion_tools_values[0] is None or companion_tools_values[1] is None:
            raise RuntimeCompositionError("companion tools configuration is incomplete")
        try:
            companion_tools_configuration = CompanionToolsConfiguration(
                audience=companion_tools_values[0],
                service_account_email=companion_tools_values[1],
            )
        except ValueError as error:
            raise RuntimeCompositionError("companion tools configuration is invalid") from error
        companion_tools_authenticator = companion_tool_authenticator or CompanionToolAuthenticator(
            companion_tools_configuration
        )
        if companion_tools_authenticator.configuration != companion_tools_configuration:
            raise RuntimeCompositionError("companion tool authenticator configuration mismatch")
        companion_tools_repository = CompanionToolsRepository(
            backend,
            namespace=config.storage.namespace,
            calls=call_repository,
        )
        # UIM-72: only wire the loop-close when a kit repository actually
        # exists (i.e. the paired text/provider feature is configured) --
        # with no kit there is no gate to ever complete.
        gate_completion = (
            GateCompletion(
                backend,
                namespace=config.storage.namespace,
                publisher=broadcaster,
                known_tool_outcomes=config.provider.known_tool_outcomes,
            )
            if kit_repository is not None
            else None
        )
        companion_tools_service = CompanionToolService(
            repository=companion_tools_repository,
            directory=package.directory,
            complete_gate_by_action=(
                gate_completion.complete_gate_by_action if gate_completion is not None else None
            ),
        )

    media_service: MediaService | None = None
    provider_bidi_events = (
        BidiProviderEventAdapter(application=provider_application)
        if provider_application is not None
        else None
    )
    if media_registry is not None and call_service is not None and access_service is not None:
        assert media_lifecycle is not None
        media_service = MediaService(
            access_service=access_service,
            call_service=call_service,
            registry=media_registry,
            lifecycle=media_lifecycle,
            provider_events=provider_bidi_events,
            allowed_origins={config.server.allowed_origin},
            max_call_seconds=config.limits.max_call_seconds,
        )
        media_lifecycle.bind_runtime(media_service)

    bidi_assist: BidiAssistManager | None = None
    if (
        provider_bidi_events is not None
        and config.provider.bidi_streaming_assist
        and (
            bidi_client_factory is not None
            or (provider_client is None and provider_client_factory is None)
        )
    ):
        bidi_assist = BidiAssistManager(
            bidi_events=provider_bidi_events,
            client_factory=bidi_client_factory,
        )
        if provider_lifecycle is not None:
            provider_lifecycle.bind_bidi_assist(bidi_assist)
    if kit_provider is not None:
        kit_provider.bind_streaming_assist(
            voice_suggestion_sender=(
                media_service.send_agent_suggestion_input if media_service is not None else None
            ),
            bidi_assist=bidi_assist,
            bidi_events=provider_bidi_events,
        )

    telephony_settings: TwilioSettings | None = None
    telephony_repository: TelephonyRepository | None = None
    telephony_service: PhoneService | None = None
    telephony_bridge: PhoneMediaBridge | None = None
    if config.telephony.enabled:
        # The bridge is constructed first: PhoneService takes its drain as a
        # dependency, so the drain target must exist before the service does.
        telephony_settings = twilio_settings or TwilioSettings.from_environment()
        if telephony_settings is None:
            raise RuntimeCompositionError(
                "telephony requires CONSOLE_TWILIO_* environment configuration"
            )
        assert call_service is not None and presenter_repository is not None
        if provider_bidi_events is None:
            raise RuntimeCompositionError(
                "telephony requires a configured provider for the participant stream"
            )
        twilio_client = TwilioClient(telephony_settings)
        telephony_repository = TelephonyRepository(
            backend,
            namespace=config.storage.namespace,
            calls=call_repository,
            presenters=presenter_repository,
        )
        telephony_bridge = PhoneMediaBridge(
            call_service=call_service,
            telephony_repository=telephony_repository,
            provider_events=provider_bidi_events,
            event_log_factory=event_log_factory,
            account_sid=telephony_settings.account_sid,
            finish_parent_call=twilio_client.finish,
        )
        telephony_service = PhoneService(
            settings=telephony_settings,
            twilio=twilio_client,
            call_service=call_service,
            telephony_repository=telephony_repository,
            media_drain=telephony_bridge.drain,
            clock=call_service.clock,
        )

    return AppRuntime(
        document_backend=backend,
        broadcaster=broadcaster,
        event_log_factory=event_log_factory,
        lifecycle=lifecycle,
        package=package,
        rate_fence=rate_fence,
        deadline_monitor=deadline_monitor,
        access_repository=access_repository,
        access_service=access_service,
        access_adapter=access_adapter,
        call_repository=call_repository,
        call_service=call_service,
        provider_client=live_client,
        provider_lifecycle=provider_lifecycle,
        provider_repository=provider_repository,
        provider_application=provider_application,
        provider_bidi_events=provider_bidi_events,
        bidi_assist=bidi_assist,
        provider_pull_ingress=provider_pull_ingress,
        uim_notifier=uim_notifier,
        uim_conversation_profile=uim_conversation_profile,
        kit_authority=kit_authority,
        kit_repository=kit_repository,
        kit_provider=kit_provider,
        kit_service=kit_service,
        presenter_kit_authority=presenter_kit_authority,
        presenter_kit_service=presenter_kit_service,
        message_repository=message_repository,
        message_service=message_service,
        media_registry=media_registry,
        media_lifecycle=media_lifecycle,
        media_service=media_service,
        presenter_repository=presenter_repository,
        presenter_service=presenter_service,
        presenter_message_repository=presenter_message_repository,
        presenter_message_service=presenter_message_service,
        submission_locks=submission_locks,
        companion_tools_configuration=companion_tools_configuration,
        companion_tools_authenticator=companion_tools_authenticator,
        companion_tools_repository=companion_tools_repository,
        companion_tools_service=companion_tools_service,
        telephony_settings=telephony_settings,
        telephony_repository=telephony_repository,
        telephony_service=telephony_service,
        telephony_bridge=telephony_bridge,
        cue_service=cue_service,
    )
