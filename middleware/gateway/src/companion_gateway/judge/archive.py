"""Consolidated post-call bundle persistence via DocumentBackend."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, Literal

from companion_gateway.judge.models import (
    CallEvaluation,
    CompletedCallBundle,
    TranscriptTurnRecord,
)
from companion_gateway.runtime.documents import DocumentBackend
from companion_gateway.runtime.store import EventLog


class CallArchiveService:
    """Persists one self-contained CompletedCallBundle per ended call."""

    def __init__(self, backend: DocumentBackend, *, namespace: str = "demo-console") -> None:
        self._backend = backend
        self._namespace = namespace

    @property
    def collection_path(self) -> str:
        return f"namespaces/{self._namespace}/archived_calls"

    def document_path(self, call_id: str) -> str:
        return f"{self.collection_path}/{call_id}"

    def record_completed_call(self, bundle: CompletedCallBundle) -> CompletedCallBundle:
        self._backend.set(
            self.document_path(bundle.call_id),
            bundle.model_dump(mode="json"),
        )
        return bundle

    def _resolve_participant_emails(
        self,
        call_id: str,
        *,
        agent_email: str | None = None,
        caller_email: str | None = None,
    ) -> tuple[str | None, str | None]:
        resolved_agent = agent_email
        resolved_caller = caller_email
        if resolved_agent and resolved_caller:
            return resolved_agent, resolved_caller

        call_participants = self._backend.get(
            f"namespaces/{self._namespace}/callParticipants/{call_id}"
        )
        if isinstance(call_participants, dict):
            raw_agent = call_participants.get("agent_email")
            if not resolved_agent and isinstance(raw_agent, str):
                resolved_agent = raw_agent
            raw_caller = call_participants.get("caller_email")
            if not resolved_caller and isinstance(raw_caller, str):
                resolved_caller = raw_caller

        if resolved_agent and resolved_caller:
            return resolved_agent, resolved_caller

        room_doc = self._backend.get(f"namespaces/{self._namespace}/accessState/room")
        if isinstance(room_doc, dict):
            for role_field, attr_name in (
                ("agent_session_id", "agent"),
                ("caller_session_id", "caller"),
            ):
                session_id = room_doc.get(role_field)
                if isinstance(session_id, str) and session_id:
                    session_doc = self._backend.get(
                        f"namespaces/{self._namespace}/participantSessions/{session_id}"
                    )
                    if isinstance(session_doc, dict):
                        email = session_doc.get("user_email")
                        if isinstance(email, str) and email:
                            if attr_name == "agent" and not resolved_agent:
                                resolved_agent = email
                            elif attr_name == "caller" and not resolved_caller:
                                resolved_caller = email

        if not resolved_agent or not resolved_caller:
            sessions = self._backend.list_collection(
                f"namespaces/{self._namespace}/participantSessions", limit=20
            )
            for session_doc in sessions:
                if not isinstance(session_doc, dict):
                    continue
                email = session_doc.get("user_email")
                role = session_doc.get("role")
                if isinstance(email, str) and email:
                    if role == "agent" and not resolved_agent:
                        resolved_agent = email
                    elif role == "caller" and not resolved_caller:
                        resolved_caller = email

        return resolved_agent, resolved_caller

    def archive_from_event_log(
        self,
        *,
        call_id: str,
        log: EventLog,
        modality: Literal["chat", "voice"] = "chat",
        seating: Literal["single-player", "paired", "telephony"] = "single-player",
        agent_email: str | None = None,
        caller_email: str | None = None,
    ) -> CompletedCallBundle:
        events = log.replay(after_sequence=0)
        transcript: list[TranscriptTurnRecord] = []
        companion_guidances: list[dict[str, Any]] = []
        tool_calls: list[dict[str, Any]] = []
        summary: dict[str, Any] | None = None
        started_at: datetime | None = events[0].occurred_at if events else None

        for event in events:
            payload = event.payload.model_dump(mode="json")
            ptype = payload.get("type")
            if ptype == "human_message":
                speaker_raw = str(
                    payload.get("authorRole")
                    or payload.get("author_role")
                    or payload.get("speaker")
                    or "caller"
                ).upper()
                speaker: Literal["CALLER", "AGENT", "SYSTEM"] = (
                    "AGENT" if "AGENT" in speaker_raw else "CALLER"
                )
                transcript.append(
                    TranscriptTurnRecord(
                        speaker=speaker,
                        text=str(payload.get("text", "")),
                        timestamp=event.occurred_at,
                    )
                )
            elif ptype == "proactive_guidance":
                companion_guidances.append(payload)
            elif ptype == "tool_execution":
                tool_calls.append(payload)
            elif ptype == "summary":
                summary = payload

        resolved_agent_email, resolved_caller_email = self._resolve_participant_emails(
            call_id,
            agent_email=agent_email,
            caller_email=caller_email,
        )

        bundle = CompletedCallBundle(
            call_id=call_id,
            started_at=started_at,
            ended_at=datetime.now(UTC),
            modality=modality,
            seating=seating,
            agent_email=resolved_agent_email,
            caller_email=resolved_caller_email,
            transcript=transcript,
            companion_guidances=companion_guidances,
            tool_calls=tool_calls,
            summary=summary,
        )
        return self.record_completed_call(bundle)

    def get_call(self, call_id: str) -> CompletedCallBundle | None:
        raw = self._backend.get(self.document_path(call_id))
        if raw is None:
            return None
        return CompletedCallBundle.model_validate(raw)

    def list_calls(self, *, limit: int = 50) -> list[CompletedCallBundle]:
        docs = self._backend.list_collection(self.collection_path, limit=min(max(limit, 1), 200))
        bundles = [CompletedCallBundle.model_validate(doc) for doc in docs]
        return sorted(bundles, key=lambda item: item.ended_at, reverse=True)

    def attach_evaluation(self, call_id: str, evaluation: CallEvaluation) -> CompletedCallBundle | None:
        existing = self.get_call(call_id)
        if existing is None:
            return None
        updated = existing.model_copy(update={"evaluation": evaluation})
        self._backend.set(
            self.document_path(call_id),
            updated.model_dump(mode="json"),
            merge=True,
        )
        return updated
