"""Validated Agent Assist REST transport and call-owned provider lifecycle.

The browser-facing runtime never receives raw provider messages or resource
names. This module owns regional routing, quota attribution, input bounds,
safe failures, deterministic setup reconciliation, and terminal completion.
The legacy public methods remain available for the existing controller while
``setup``/``reconcile_setup`` provide the durable-runtime integration seam.
"""

from __future__ import annotations

import json
import logging
import re
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol

import grpc
import httpx

from companion_gateway.media.provider_stream import (
    close_cached_clients,
    get_participants_client,
)
from companion_gateway.provider.auth import AdcTokenSource
from companion_gateway.provider.tts_tags import strip_tts_inline_tags
from companion_gateway.provider.warm_handoff import (
    WarmHandoffContext,
    WarmHandoffTurn,
    build_warm_handoff_batch_messages,
    execute_seed_warm_handoff,
    format_consolidated_va_transcript,
    normalize_warm_handoff_turns,
)
from companion_gateway.uim.reactive_grpc import (
    ReactiveStreamFn,
    ReactiveStreamStatusError,
    collect_reactive_suggestion_envelope,
)

_SEGMENT = r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}"
_PROFILE_SEGMENT = r"(?!\.{1,2}$)[A-Za-z0-9_.:-]{1,128}"
_PROJECT = r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}"
_LOCATION = r"[a-z0-9][a-z0-9-]{0,62}"
_PROFILE_RE = re.compile(
    rf"^projects/(?P<project>{_PROJECT})/locations/(?P<location>{_LOCATION})/"
    rf"conversationProfiles/(?P<resource>{_PROFILE_SEGMENT})$"
)
_CONVERSATION_RE = re.compile(
    rf"^projects/(?P<project>{_PROJECT})/locations/(?P<location>{_LOCATION})/"
    rf"conversations/(?P<resource>{_SEGMENT})$"
)
_PARTICIPANT_RE = re.compile(
    rf"^projects/(?P<project>{_PROJECT})/locations/(?P<location>{_LOCATION})/"
    rf"conversations/(?P<conversation>{_SEGMENT})/participants/(?P<resource>{_SEGMENT})$"
)
_MESSAGE_RE = re.compile(
    rf"^(?P<conversation>projects/(?P<project>{_PROJECT})/locations/"
    rf"(?P<location>{_LOCATION})/conversations/(?P<conversation_id>{_SEGMENT}))/"
    rf"messages/(?P<resource>{_SEGMENT})$"
)
_CALL_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$")
_LANGUAGE_RE = re.compile(r"^[A-Za-z]{2,8}(?:-[A-Za-z0-9]{1,8}){0,3}$")
_TEXT_LIMIT = 4_000
_REQUIRED_HUMAN_ROLES = ("HUMAN_AGENT", "END_USER")
_ROLES = ("HUMAN_AGENT", "END_USER", "AUTOMATED_AGENT")
MAX_SUGGESTION_INPUT_PARAMETERS = 11
RESERVED_PARAMETER_CAPACITY = 2
MAX_BUSINESS_PARAMETERS = MAX_SUGGESTION_INPUT_PARAMETERS - RESERVED_PARAMETER_CAPACITY  # 9
MAX_PARAMETER_KEY_LENGTH = 80
MAX_PARAMETER_VALUE_LENGTH = 200

# CONFIRM, REVISE, and CANCEL are supported on SuggestionInput.Action.
_SUGGESTION_INPUT_ACTIONS = frozenset({"CONFIRM", "REVISE", "CANCEL"})
_MAX_SUGGESTION_INPUT_PARAMETERS = MAX_SUGGESTION_INPUT_PARAMETERS

# Known configuration failures observed in the validated source. The raw
# message is used only for classification and never retained in the exception.
_ERROR_CODES = (
    ("generators", "GENERATORS_NOT_CONFIGURED"),
    ("CONVERSATION_SUMMARIZATION", "SUMMARIZATION_NOT_CONFIGURED"),
)


class TokenSource(Protocol):
    async def token(self) -> str: ...


@dataclass(frozen=True, slots=True)
class ProviderRequestTarget:
    project_id: str
    location_id: str
    rest_endpoint: str


@dataclass(frozen=True, slots=True)
class ProviderBinding:
    conversation_id: str
    conversation_name: str
    agent_participant_id: str
    agent_participant_name: str
    caller_participant_id: str
    caller_participant_name: str


@dataclass(frozen=True, slots=True)
class ProviderMessageSubmission:
    """Internal exact message identity returned by an analyze call."""

    provider_conversation_name: str
    provider_message_name: str
    suggestion_results: tuple[Mapping[str, Any], ...] = ()


@dataclass(frozen=True, slots=True)
class ProviderReactiveSubmission(ProviderMessageSubmission):
    """Internal exact message identity returned by a reactive analyze call."""


_LOGGER = logging.getLogger("companion_gateway.provider")


class ProviderError(Exception):
    """Privacy-safe provider failure with stable machine-readable identity."""

    def __init__(self, status: int, code: str) -> None:
        super().__init__(f"provider error {status}: {code}")
        self.status = status
        self.code = code


class ProviderOutcomeUnknown(ProviderError):
    """A mutation may have succeeded but its response was not observed."""

    def __init__(self) -> None:
        super().__init__(503, "PROVIDER_OUTCOME_UNKNOWN")


def _invalid(code: str = "INVALID_PROVIDER_INPUT") -> ProviderError:
    return ProviderError(422, code)


def _provider_message(body: Mapping[str, Any]) -> str:
    """The provider's own error message, bounded, for the server log only."""
    raw_error = body.get("error")
    error = raw_error if isinstance(raw_error, Mapping) else {}
    return str(error.get("message") or "")[:300]


def _classify(status: int, body: Mapping[str, Any]) -> ProviderError:
    raw_error = body.get("error")
    error = raw_error if isinstance(raw_error, Mapping) else {}
    provider_status = str(error.get("status") or "")
    message = str(error.get("message") or "")
    for needle, code in _ERROR_CODES:
        if needle in message:
            return ProviderError(status, code)
    if status == 404 or provider_status == "NOT_FOUND":
        return ProviderError(status, "PROVIDER_NOT_FOUND")
    if status == 409 or provider_status == "ALREADY_EXISTS":
        return ProviderError(status, "PROVIDER_ALREADY_EXISTS")
    if provider_status == "FAILED_PRECONDITION" and "complete" in message.lower():
        return ProviderError(status, "PROVIDER_ALREADY_COMPLETE")
    if status == 400 or provider_status == "INVALID_ARGUMENT":
        return ProviderError(status, "PROVIDER_INVALID_ARGUMENT")
    if status in {401, 403}:
        return ProviderError(status, "PROVIDER_AUTHORIZATION_FAILED")
    if status == 429:
        return ProviderError(status, "PROVIDER_RATE_LIMITED")
    if status >= 500:
        return ProviderError(status, "PROVIDER_UNAVAILABLE")
    return ProviderError(status, "PROVIDER_ERROR")


def deterministic_conversation_id(call_id: str) -> str:
    """Map one bounded application call identity to one provider identity."""

    if _CALL_ID_RE.fullmatch(call_id) is None:
        raise _invalid()
    digest = uuid.uuid5(uuid.NAMESPACE_URL, f"gecx-agent-assist:{call_id}").hex
    return f"demo-{digest}"


def provider_request_target(resource_name: str) -> ProviderRequestTarget:
    """Resolve only supported full provider resources to a regional target."""

    match = (
        _PROFILE_RE.fullmatch(resource_name)
        or _CONVERSATION_RE.fullmatch(resource_name)
        or _PARTICIPANT_RE.fullmatch(resource_name)
    )
    if match is None:
        raise _invalid("INVALID_PROVIDER_CONFIGURATION")
    project = match.group("project")
    location = match.group("location")
    host = "dialogflow.googleapis.com" if location == "global" else f"{location}-dialogflow.googleapis.com"
    return ProviderRequestTarget(
        project_id=project,
        location_id=location,
        rest_endpoint=f"https://{host}/v2beta1/",
    )


def _suggestion_results(
    response: Mapping[str, Any],
) -> tuple[Mapping[str, Any], ...]:
    """Read the suggestions an analyze response carried, under either key."""

    collected: list[Mapping[str, Any]] = []
    for key in ("humanAgentSuggestionResults", "suggestionResults", "endUserSuggestionResults"):
        raw = response.get(key)
        if isinstance(raw, Sequence) and not isinstance(raw, (str, bytes)):
            collected.extend(entry for entry in raw if isinstance(entry, Mapping))
    return tuple(collected)


class DialogflowClient:
    """One frozen profile, one regional endpoint, and one owned HTTP client."""

    def __init__(
        self,
        project: str,
        location: str,
        conversation_profile_id: str,
        *,
        token_source: TokenSource | None = None,
        http_client: httpx.AsyncClient | None = None,
        timeout_seconds: float = 30.0,
        ingest_metadata_on_setup: bool = False,
        reactive_stream_fn: ReactiveStreamFn | None = None,
    ) -> None:
        profile = f"projects/{project}/locations/{location}/conversationProfiles/{conversation_profile_id}"
        try:
            target = provider_request_target(profile)
        except ProviderError as error:
            raise ProviderError(422, "INVALID_PROVIDER_CONFIGURATION") from error
        if not 0 < timeout_seconds <= 120:
            raise ProviderError(422, "INVALID_PROVIDER_CONFIGURATION")
        self._project = target.project_id
        self._location = target.location_id
        self._profile = profile
        self._parent = f"projects/{self._project}/locations/{self._location}"
        self._base_url = target.rest_endpoint
        self._tokens = token_source or AdcTokenSource()
        self._http = http_client or httpx.AsyncClient()
        self._owns_http = http_client is None
        self._timeout_seconds = timeout_seconds
        self._ingest_metadata_on_setup = ingest_metadata_on_setup
        self._reactive_stream_fn = reactive_stream_fn

    @property
    def conversation_profile_name(self) -> str:
        """Server-internal profile identity used for exact binding registration."""

        return self._profile

    async def aclose(self) -> None:
        if self._owns_http:
            await self._http.aclose()

    def _require_bound_resource(
        self,
        resource_name: str,
        pattern: re.Pattern[str],
    ) -> re.Match[str]:
        match = pattern.fullmatch(resource_name)
        if (
            match is None
            or match.group("project") != self._project
            or match.group("location") != self._location
        ):
            raise _invalid()
        return match

    def _require_bound_conversation(self, conversation_name: str) -> re.Match[str]:
        return self._require_bound_resource(conversation_name, _CONVERSATION_RE)

    def _require_bound_participant(self, participant_name: str) -> re.Match[str]:
        return self._require_bound_resource(participant_name, _PARTICIPANT_RE)

    def _validate_returned_resource(
        self,
        resource_name: str,
        pattern: re.Pattern[str],
    ) -> re.Match[str]:
        try:
            return self._require_bound_resource(resource_name, pattern)
        except ProviderError:
            raise ProviderError(502, "INVALID_PROVIDER_RESPONSE") from None

    async def _call(
        self,
        method: str,
        path: str,
        body: Mapping[str, Any] | None = None,
        *,
        params: Mapping[str, str] | None = None,
    ) -> dict[str, Any]:
        try:
            token = await self._tokens.token()
        except Exception:
            raise ProviderError(503, "PROVIDER_AUTHENTICATION_UNAVAILABLE") from None
        try:
            response = await self._http.request(
                method,
                f"{self._base_url}{path}",
                json=dict(body) if body is not None else None,
                params=dict(params) if params is not None else None,
                headers={
                    "Authorization": f"Bearer {token}",
                    "Content-Type": "application/json",
                    "x-goog-user-project": self._project,
                },
                timeout=self._timeout_seconds,
            )
        except httpx.RequestError:
            if method in {"POST", "PUT", "PATCH", "DELETE"}:
                raise ProviderOutcomeUnknown() from None
            raise ProviderError(503, "PROVIDER_UNAVAILABLE") from None
        try:
            decoded = response.json()
        except ValueError:
            raise ProviderError(502, "INVALID_PROVIDER_RESPONSE") from None
        payload = decoded if isinstance(decoded, dict) else {}
        if response.status_code >= 400:
            error = _classify(response.status_code, payload)
            _LOGGER.warning(
                "provider call rejected: %s %s -> %s %s: %s",
                method,
                path.rsplit(":", 1)[-1] if ":" in path else path.rsplit("/", 1)[-1],
                response.status_code,
                error.code,
                _provider_message(payload),
            )
            raise error
        if not isinstance(decoded, dict):
            raise ProviderError(502, "INVALID_PROVIDER_RESPONSE")
        return decoded

    async def create_conversation(self) -> dict[str, Any]:
        """Compatibility facade for the current single-operator controller."""

        response = await self._call(
            "POST",
            f"{self._parent}/conversations",
            {"conversationProfile": self._profile},
        )
        name = str(response.get("name") or "")
        self._validate_returned_resource(name, _CONVERSATION_RE)
        return response

    async def create_participant(
        self,
        conversation_name: str,
        role: str,
    ) -> dict[str, Any]:
        self._require_bound_conversation(conversation_name)
        if role not in _ROLES:
            raise _invalid()
        response = await self._call(
            "POST",
            f"{conversation_name}/participants",
            {"role": role},
        )
        name = str(response.get("name") or "")
        self._validate_returned_resource(name, _PARTICIPANT_RE)
        if not name.startswith(f"{conversation_name}/participants/"):
            raise ProviderError(502, "PROVIDER_RESOURCE_MISMATCH")
        if str(response.get("role") or "") != role:
            raise ProviderError(502, "PROVIDER_PARTICIPANT_ROLE_CONFLICT")
        return response

    async def ingest_gka_end_user_metadata(
        self,
        conversation_name: str,
        extra_metadata: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Seed ``gka_end_user_metadata`` with ``X-CES-Session-Id`` for Companion tools."""

        self._require_bound_conversation(conversation_name)
        metadata: dict[str, Any] = {"X-CES-Session-Id": conversation_name}
        if extra_metadata:
            for key, value in extra_metadata.items():
                if str(key).strip():
                    metadata[str(key)] = value
        return await self._call(
            "POST",
            f"{conversation_name}:ingestContextReferences",
            {
                "contextReferences": {
                    "gka_end_user_metadata": {
                        "contextContents": [
                            {
                                "content": json.dumps(metadata, sort_keys=True),
                                "contentFormat": "JSON",
                            }
                        ],
                        "updateMode": "OVERWRITE",
                    }
                }
            },
        )

    async def analyze_content(
        self,
        participant_name: str,
        text: str,
        language_code: str = "en-US",
    ) -> dict[str, Any]:
        self._require_bound_participant(participant_name)
        if not text.strip() or len(text) > _TEXT_LIMIT:
            raise _invalid()
        if len(language_code) > 35 or _LANGUAGE_RE.fullmatch(language_code) is None:
            raise _invalid()
        return await self._call(
            "POST",
            f"{participant_name}:analyzeContent",
            {"textInput": {"text": text, "languageCode": language_code}},
        )

    async def reactive_query(
        self,
        participant_name: str,
        query: str,
        *,
        request_id: str,
        message_send_time: datetime,
        language_code: str = "en-US",
    ) -> ProviderReactiveSubmission:
        """Submit one HUMAN_AGENT reactive query with stable provider identity."""

        self._require_bound_participant(participant_name)
        if not query.strip() or len(query) > _TEXT_LIMIT:
            raise _invalid()
        if len(language_code) > 35 or _LANGUAGE_RE.fullmatch(language_code) is None:
            raise _invalid()
        if _CALL_ID_RE.fullmatch(request_id) is None or len(request_id) < 8:
            raise _invalid()
        if message_send_time.tzinfo is None or message_send_time.utcoffset() is None:
            raise _invalid()
        conversation_name = participant_name.rsplit("/participants/", 1)[0]
        try:
            token = await self._tokens.token()
        except Exception:
            raise ProviderError(503, "PROVIDER_AUTHENTICATION_UNAVAILABLE") from None
        try:
            response = await collect_reactive_suggestion_envelope(
                participant_name,
                conversation_name,
                query,
                access_token=token,
                user_project=self._project,
                location=self._location,
                timeout_seconds=self._timeout_seconds,
                message_id=f"reactive-{request_id}",
                stream_fn=self._reactive_stream_fn,
            )
        except ReactiveStreamStatusError as exc:
            if exc.code in {4, 14}:
                raise ProviderOutcomeUnknown() from None
            if exc.code == 8:
                raise ProviderError(429, "PROVIDER_RATE_LIMITED") from None
            if exc.code == 5:
                raise ProviderError(404, "PROVIDER_NOT_FOUND") from None
            if exc.code in {7, 16}:
                raise ProviderError(403, "PROVIDER_PERMISSION_DENIED") from None
            raise ProviderError(400, "PROVIDER_REACTIVE_REJECTED") from None
        except grpc.aio.AioRpcError as exc:
            code = exc.code()
            if code in {grpc.StatusCode.DEADLINE_EXCEEDED, grpc.StatusCode.UNAVAILABLE}:
                raise ProviderOutcomeUnknown() from None
            if code == grpc.StatusCode.RESOURCE_EXHAUSTED:
                raise ProviderError(429, "PROVIDER_RATE_LIMITED") from None
            if code == grpc.StatusCode.NOT_FOUND:
                raise ProviderError(404, "PROVIDER_NOT_FOUND") from None
            if code in {grpc.StatusCode.PERMISSION_DENIED, grpc.StatusCode.UNAUTHENTICATED}:
                raise ProviderError(403, "PROVIDER_PERMISSION_DENIED") from None
            raise ProviderError(502, "PROVIDER_REACTIVE_FAILED") from None
        except TimeoutError:
            raise ProviderOutcomeUnknown() from None
        except ProviderError:
            raise
        except Exception:
            raise ProviderError(502, "PROVIDER_REACTIVE_FAILED") from None
        submission = self._message_submission(response, participant_name)
        return ProviderReactiveSubmission(
            provider_conversation_name=submission.provider_conversation_name,
            provider_message_name=submission.provider_message_name,
            suggestion_results=submission.suggestion_results,
        )

    async def submit_suggestion_input(
        self,
        participant_name: str,
        *,
        action: str,
        answer_record: str,
        parameters: Mapping[str, str],
        request_id: str,
        message_send_time: datetime,
    ) -> None:
        """Confirm, revise, or cancel a ``NEEDS_CONFIRMATION`` tool on this HUMAN_AGENT."""

        self._require_bound_participant(participant_name)
        if action not in _SUGGESTION_INPUT_ACTIONS:
            raise _invalid()
        if not answer_record.strip() or len(answer_record) > _TEXT_LIMIT:
            raise _invalid()
        if action == "CANCEL":
            if parameters:
                raise _invalid()
            parameters_to_send: dict[str, str] = {}
        else:
            if len(parameters) > MAX_SUGGESTION_INPUT_PARAMETERS:
                raise _invalid()
            for key, value in parameters.items():
                if not key or len(key) > MAX_PARAMETER_KEY_LENGTH or len(value) > MAX_PARAMETER_VALUE_LENGTH:
                    raise _invalid()
            parameters_to_send = dict(parameters)
        if _CALL_ID_RE.fullmatch(request_id) is None or len(request_id) < 8:
            raise _invalid()
        if message_send_time.tzinfo is None or message_send_time.utcoffset() is None:
            raise _invalid()
        await self._call(
            "POST",
            f"{participant_name}:analyzeContent",
            {
                "suggestionInput": {
                    "action": action,
                    "answerRecord": answer_record,
                    "parameters": parameters_to_send,
                    "sendTime": message_send_time.isoformat(),
                },
                "requestId": request_id,
                "messageSendTime": message_send_time.isoformat(),
            },
        )

    async def send_human_message(
        self,
        participant_name: str,
        text: str,
        *,
        request_id: str,
        message_send_time: datetime,
        language_code: str = "en-US",
    ) -> ProviderMessageSubmission:
        """Send one role-bound human turn with a replay-stable request identity."""

        self._require_bound_participant(participant_name)
        if not text.strip() or len(text) > _TEXT_LIMIT:
            raise _invalid()
        if len(language_code) > 35 or _LANGUAGE_RE.fullmatch(language_code) is None:
            raise _invalid()
        if _CALL_ID_RE.fullmatch(request_id) is None or len(request_id) < 8:
            raise _invalid()
        if message_send_time.tzinfo is None or message_send_time.utcoffset() is None:
            raise _invalid()
        response = await self._call(
            "POST",
            f"{participant_name}:analyzeContent",
            {
                "textInput": {"text": text, "languageCode": language_code},
                "requestId": request_id,
                "messageSendTime": message_send_time.isoformat(),
            },
        )
        return self._message_submission(response, participant_name)

    def _message_submission(
        self,
        response: Mapping[str, Any],
        participant_name: str,
    ) -> ProviderMessageSubmission:
        message = response.get("message")
        if not isinstance(message, Mapping):
            raise ProviderError(502, "INVALID_PROVIDER_RESPONSE")
        message_name = str(message.get("name") or "")
        message_match = self._validate_returned_resource(message_name, _MESSAGE_RE)
        conversation_name = message_match.group("conversation")
        expected_conversation = participant_name.rsplit("/participants/", 1)[0]
        if conversation_name != expected_conversation:
            raise ProviderError(502, "PROVIDER_RESOURCE_MISMATCH")
        return ProviderMessageSubmission(
            provider_conversation_name=conversation_name,
            provider_message_name=message_name,
            suggestion_results=_suggestion_results(response),
        )

    async def suggest_conversation_summary(
        self,
        conversation_name: str,
    ) -> dict[str, Any]:
        """Compatibility facade for the current summary response shape."""

        self._require_bound_conversation(conversation_name)
        return await self._call(
            "POST",
            f"{conversation_name}/suggestions:suggestConversationSummary",
            {},
        )

    async def generate_summary(self, conversation_name: str) -> dict[str, Any]:
        """Validated Companion generator request for the durable runtime."""

        self._require_bound_conversation(conversation_name)
        return await self._call(
            "POST",
            f"{conversation_name}/suggestions:generate",
            {"triggerEvents": ["MANUAL_CALL"]},
        )

    async def _complete_once(self, conversation_name: str) -> dict[str, Any]:
        try:
            return await self._call("POST", f"{conversation_name}:complete", {})
        except ProviderError as error:
            if error.code in {"PROVIDER_NOT_FOUND", "PROVIDER_ALREADY_COMPLETE"}:
                return {}
            raise

    async def complete_conversation(self, conversation_name: str) -> dict[str, Any]:
        """Complete idempotently, retrying one ambiguous terminal mutation."""

        self._require_bound_conversation(conversation_name)
        try:
            return await self._complete_once(conversation_name)
        except ProviderOutcomeUnknown:
            return await self._complete_once(conversation_name)

    def _conversation_name(self, call_id: str) -> str:
        return f"{self._parent}/conversations/{deterministic_conversation_id(call_id)}"

    async def setup(self, call_id: str) -> ProviderBinding:
        """Create or reconcile the deterministic conversation and its two roles."""

        conversation_id = deterministic_conversation_id(call_id)
        expected_name = f"{self._parent}/conversations/{conversation_id}"
        try:
            created = await self._call(
                "POST",
                f"{self._parent}/conversations",
                {"conversationProfile": self._profile},
                params={"conversationId": conversation_id},
            )
        except (ProviderOutcomeUnknown, ProviderError) as error:
            if not isinstance(error, ProviderOutcomeUnknown) and error.code != "PROVIDER_ALREADY_EXISTS":
                raise
            binding = await self._reconcile_after_unknown_create(
                expected_name,
                conversation_id,
                original_error=error,
            )
            await self._maybe_seed_setup_metadata(binding.conversation_name)
            return binding
        self._validate_conversation(created, expected_name)
        binding = await self._reconcile_participants(
            conversation_id,
            expected_name,
            create_missing=True,
        )
        await self._maybe_seed_setup_metadata(binding.conversation_name)
        return binding

    async def _maybe_seed_setup_metadata(self, conversation_name: str) -> None:
        if not self._ingest_metadata_on_setup:
            return
        try:
            await self.ingest_gka_end_user_metadata(conversation_name)
        except ProviderError as error:
            _LOGGER.debug(
                "gka_end_user_metadata setup ingestion skipped (%s %s)",
                error.status,
                error.code,
            )

    async def _reconcile_after_unknown_create(
        self,
        expected_name: str,
        conversation_id: str,
        *,
        original_error: ProviderError,
    ) -> ProviderBinding:
        try:
            return await self._reconcile(expected_name, conversation_id)
        except ProviderError as error:
            if error.code == "PROVIDER_NOT_FOUND":
                raise original_error from error
            raise

    async def reconcile_setup(self, call_id: str) -> ProviderBinding:
        conversation_id = deterministic_conversation_id(call_id)
        expected_name = f"{self._parent}/conversations/{conversation_id}"
        return await self._reconcile(expected_name, conversation_id)

    async def _reconcile(
        self,
        expected_name: str,
        conversation_id: str,
    ) -> ProviderBinding:
        conversation = await self._call("GET", expected_name)
        self._validate_conversation(conversation, expected_name)
        return await self._reconcile_participants(
            conversation_id,
            expected_name,
            create_missing=True,
        )

    def _validate_conversation(
        self,
        conversation: Mapping[str, Any],
        expected_name: str,
    ) -> None:
        actual_name = str(conversation.get("name") or "")
        self._validate_returned_resource(actual_name, _CONVERSATION_RE)
        if actual_name != expected_name:
            raise ProviderError(502, "PROVIDER_RESOURCE_MISMATCH")
        actual_profile = str(conversation.get("conversationProfile") or "")
        if not actual_profile:
            raise ProviderError(502, "INVALID_PROVIDER_RESPONSE")
        self._validate_returned_resource(actual_profile, _PROFILE_RE)
        if actual_profile != self._profile:
            raise ProviderError(502, "PROVIDER_PROFILE_DRIFT")

    async def _list_participants(
        self,
        conversation_name: str,
    ) -> dict[str, str]:
        found: dict[str, str] = {}
        page_token = ""
        observed_tokens: set[str] = set()
        for _ in range(5):
            params = {"pageSize": "100"}
            if page_token:
                params["pageToken"] = page_token
            response = await self._call(
                "GET",
                f"{conversation_name}/participants",
                params=params,
            )
            raw_participants = response.get("participants") or []
            if not isinstance(raw_participants, list):
                raise ProviderError(502, "INVALID_PROVIDER_RESPONSE")
            for raw_participant in raw_participants:
                if not isinstance(raw_participant, Mapping):
                    raise ProviderError(502, "INVALID_PROVIDER_RESPONSE")
                role = str(raw_participant.get("role") or "")
                if role not in _ROLES:
                    continue
                name = str(raw_participant.get("name") or "")
                self._validate_returned_resource(name, _PARTICIPANT_RE)
                if not name.startswith(f"{conversation_name}/participants/"):
                    raise ProviderError(502, "PROVIDER_RESOURCE_MISMATCH")
                if role in found:
                    raise ProviderError(502, "PROVIDER_PARTICIPANT_ROLE_CONFLICT")
                found[role] = name
            next_token = str(response.get("nextPageToken") or "")
            if not next_token:
                return found
            if len(next_token) > 2_048 or next_token in observed_tokens:
                raise ProviderError(502, "INVALID_PROVIDER_RESPONSE")
            observed_tokens.add(next_token)
            page_token = next_token
        raise ProviderError(502, "INVALID_PROVIDER_RESPONSE")

    async def _reconcile_participants(
        self,
        conversation_id: str,
        conversation_name: str,
        *,
        create_missing: bool,
    ) -> ProviderBinding:
        participants = await self._list_participants(conversation_name)
        if create_missing:
            for role in _REQUIRED_HUMAN_ROLES:
                if role in participants:
                    continue
                try:
                    created = await self.create_participant(conversation_name, role)
                except ProviderOutcomeUnknown as original_error:
                    participants = await self._list_participants(conversation_name)
                    if role not in participants:
                        raise original_error
                else:
                    participants[role] = str(created["name"])
        if any(role not in participants for role in _REQUIRED_HUMAN_ROLES):
            raise ProviderError(502, "PROVIDER_PARTICIPANTS_INCOMPLETE")
        agent_name = participants["HUMAN_AGENT"]
        caller_name = participants["END_USER"]
        return ProviderBinding(
            conversation_id=conversation_id,
            conversation_name=conversation_name,
            agent_participant_id=agent_name.rsplit("/", 1)[-1],
            agent_participant_name=agent_name,
            caller_participant_id=caller_name.rsplit("/", 1)[-1],
            caller_participant_name=caller_name,
        )

    async def cleanup_orphan(self, call_id: str) -> bool:
        """Best-effort cleanup for a deterministic setup whose commit failed."""

        try:
            await self.complete_conversation(self._conversation_name(call_id))
        except ProviderError:
            return False
        return True

    async def seed_warm_handoff(
        self,
        conversation_name: str,
        handoff: WarmHandoffContext,
        *,
        end_user_participant_name: str,
        human_agent_participant_name: str | None = None,
        va_participant_name: str | None = None,
        consolidate: bool = True,
        base_time: datetime | None = None,
        summary: str = "",
    ) -> dict[str, Any]:
        """Seed VA transcript + context references and transition to HUMAN_ASSIST_STAGE."""

        return await execute_seed_warm_handoff(
            self,
            conversation_name,
            handoff,
            end_user_participant_name=end_user_participant_name,
            human_agent_participant_name=human_agent_participant_name,
            va_participant_name=va_participant_name,
            consolidate=consolidate,
            base_time=base_time,
            summary=summary,
        )

    async def warm_handoff_to_human_assist(
        self,
        conversation_name: str,
        *,
        va_turns: Sequence[WarmHandoffTurn | Mapping[str, Any]],
        context_references: Mapping[str, str] | None = None,
        end_user_participant_name: str,
        human_agent_participant_name: str | None = None,
        va_participant_name: str | None = None,
        consolidate: bool = True,
        base_time: datetime | None = None,
        summary: str = "",
    ) -> dict[str, Any]:
        handoff = WarmHandoffContext(
            va_turns=normalize_warm_handoff_turns(va_turns),
            context_references=dict(context_references or {}),
            summary=summary,
        )
        return await self.seed_warm_handoff(
            conversation_name,
            handoff,
            end_user_participant_name=end_user_participant_name,
            human_agent_participant_name=human_agent_participant_name,
            va_participant_name=va_participant_name,
            consolidate=consolidate,
            base_time=base_time,
            summary=summary,
        )


async def seed_warm_handoff(
    client: DialogflowClient,
    conversation_name: str,
    handoff: WarmHandoffContext,
    *,
    end_user_participant_name: str,
    human_agent_participant_name: str | None = None,
    va_participant_name: str | None = None,
    consolidate: bool = True,
    base_time: datetime | None = None,
    summary: str = "",
) -> dict[str, Any]:
    return await client.seed_warm_handoff(
        conversation_name,
        handoff,
        end_user_participant_name=end_user_participant_name,
        human_agent_participant_name=human_agent_participant_name,
        va_participant_name=va_participant_name,
        consolidate=consolidate,
        base_time=base_time,
        summary=summary,
    )


async def warm_handoff_to_human_assist(
    client: DialogflowClient,
    conversation_name: str,
    *,
    va_turns: Sequence[WarmHandoffTurn | Mapping[str, Any]],
    context_references: Mapping[str, str] | None = None,
    end_user_participant_name: str,
    human_agent_participant_name: str | None = None,
    va_participant_name: str | None = None,
    consolidate: bool = True,
    base_time: datetime | None = None,
    summary: str = "",
) -> dict[str, Any]:
    return await client.warm_handoff_to_human_assist(
        conversation_name,
        va_turns=va_turns,
        context_references=context_references,
        end_user_participant_name=end_user_participant_name,
        human_agent_participant_name=human_agent_participant_name,
        va_participant_name=va_participant_name,
        consolidate=consolidate,
        base_time=base_time,
        summary=summary,
    )


__all__ = [
    "DialogflowClient",
    "MAX_BUSINESS_PARAMETERS",
    "MAX_PARAMETER_KEY_LENGTH",
    "MAX_PARAMETER_VALUE_LENGTH",
    "MAX_SUGGESTION_INPUT_PARAMETERS",
    "ProviderBinding",
    "ProviderError",
    "ProviderMessageSubmission",
    "ProviderOutcomeUnknown",
    "ProviderReactiveSubmission",
    "ProviderRequestTarget",
    "RESERVED_PARAMETER_CAPACITY",
    "TokenSource",
    "WarmHandoffContext",
    "WarmHandoffTurn",
    "build_warm_handoff_batch_messages",
    "close_cached_clients",
    "deterministic_conversation_id",
    "format_consolidated_va_transcript",
    "get_participants_client",
    "provider_request_target",
    "seed_warm_handoff",
    "strip_tts_inline_tags",
    "warm_handoff_to_human_assist",
]
