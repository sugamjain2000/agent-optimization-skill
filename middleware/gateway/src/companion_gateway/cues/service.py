"""Runtime service for the Live Keyword Cue Service (``cueService``).

When ``cueService = ON``, upstream Dialogflow / Companion Pub/Sub and inline
BiDi suggestion deliveries are suppressed at ingress while live phone audio
and speech-to-text transcription remain 100% active. Incoming transcript
turns and reactive operator inquiries are evaluated against the active YAML
Cue Bundle (Demo Cartridge) using whole-word regex boundaries (``\\b<word>\\b``)
and sequential rule gating (``after_rule_id``), deterministically emitting
``guidance.upsert``, ``workflow.update``, ``tool.execution``, and
``reactive.answer`` events to both the React Cockpit SSE stream and the
Google UI Modules Socket.IO notifier.
"""

from __future__ import annotations

import asyncio
import copy
import json
import logging
import threading
import uuid
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from hashlib import sha256
from typing import Any

from companion_gateway.cues.bundles import load_builtin_cue_bundles
from companion_gateway.cues.models import (
    CueBundle,
    CueBundleSummary,
    CueEmitItem,
    CueRuleSummary,
    CueServiceStateResponse,
    UpdateCueServiceStateRequest,
)
from companion_gateway.cues.workflow_wire import (
    WorkflowTransitionError,
    beat_guidance_payload,
    build_wire_tool_calls,
    build_wire_workflow_state,
    effective_cue_replies,
    extract_beat_coaching,
    local_tool_confirmation_reply,
    merge_persisted_workflow,
    reduce_replay_workflow_action,
    requested_workflow,
    same_workflow,
    wire_workflow_to_event_payload,
    workflow_guidance,
)
from companion_gateway.events.models import (
    CitationPart,
    CompanionMessageEventPayload,
    ConfirmationGatePayload,
    GatePendingEventPayload,
    InstructionSourcePayload,
    KnowledgeSourcePayload,
    MessagePart,
    OperationUpdateEventPayload,
    ProactiveGuidanceEventPayload,
    SuggestedActionPayload,
    SuggestedReplyPayload,
    TextPart,
    ToolExecutionEventPayload,
    ToolExecutionRecordPayload,
    WorkflowStateEventPayload,
)
from companion_gateway.runtime.store import EventLog, StoredEventRecord
from companion_gateway.uim.notifier import UimNotifier
from companion_gateway.uim.sanitize import inject_active_workflow_guidances

LOG = logging.getLogger(__name__)

_CALLER_ROLES: frozenset[str] = frozenset({"caller", "customer", "end_user"})
_AGENT_ROLES: frozenset[str] = frozenset({"agent", "human_agent", "advocate"})


class LiveCueService:
    """Thread-safe coordinator for deterministic keyword-driven demo cues."""

    def __init__(
        self,
        *,
        event_log_factory: Callable[[str], EventLog],
        uim_notifier: UimNotifier | None = None,
        uim_binding_lookup: Callable[[], str | None] | None = None,
        call_lookup: Callable[[], str | None] | None = None,
        bundles: dict[str, CueBundle] | None = None,
        default_bundle: str | None = None,
    ) -> None:
        self._lock = threading.RLock()
        self._enabled: bool = False
        self._bundles: dict[str, CueBundle] = (
            dict(bundles) if bundles is not None else load_builtin_cue_bundles()
        )
        self._active_bundle_id: str = (
            default_bundle
            if default_bundle and default_bundle in self._bundles
            else "optum-voice-pilot"
            if "optum-voice-pilot" in self._bundles
            else next(iter(self._bundles), "")
        )
        self._fired_by_call: dict[str, set[str]] = {}
        self._workflow_by_call: dict[str, dict[str, Any]] = {}
        self._event_log_factory = event_log_factory
        self._uim_notifier = uim_notifier
        self._uim_binding_lookup = uim_binding_lookup
        self._call_lookup = call_lookup

    @property
    def enabled(self) -> bool:
        with self._lock:
            return self._enabled

    def should_suppress_upstream_suggestion(self) -> bool:
        """Return True when upstream Pub/Sub & BiDi suggestions should be dropped."""
        with self._lock:
            return self._enabled

    def _resolve_call_id(self, explicit_call_id: str | None = None) -> str:
        if explicit_call_id:
            return explicit_call_id
        if self._call_lookup is not None:
            try:
                looked_up = self._call_lookup()
                if looked_up:
                    return looked_up
            except Exception:
                pass
        return "_default"

    def _resolve_provider_conversation(self, explicit: str | None = None) -> str | None:
        if explicit:
            return explicit
        if self._uim_binding_lookup is not None:
            try:
                return self._uim_binding_lookup()
            except Exception:
                return None
        return None

    def get_state(self, active_call_id: str | None = None) -> CueServiceStateResponse:
        with self._lock:
            call_id = self._resolve_call_id(active_call_id)
            fired_set = self._fired_by_call.get(call_id, set())
            fired = sorted(fired_set)
            bundle_summaries = [
                CueBundleSummary(
                    bundle_id=b.bundle_id,
                    display_name=b.display_name,
                    description=b.description,
                    recommended_mode=b.recommended_mode,
                    supported_modes=list(b.supported_modes),
                    rule_count=len(b.rules),
                )
                for b in self._bundles.values()
            ]
            active_bundle = self._bundles.get(self._active_bundle_id)
            active_rules = [
                CueRuleSummary(
                    id=r.id,
                    label=r.label,
                    word=r.match.word or (r.match.any_of[0] if r.match.any_of else ""),
                    speaker=r.match.speaker,
                    prompt=r.match.prompt,
                    after_rule_id=r.match.after_rule_id,
                    fired=r.id in fired_set,
                )
                for r in (active_bundle.rules if active_bundle else ())
            ]
            return CueServiceStateResponse(
                enabled=self._enabled,
                active_bundle_id=self._active_bundle_id,
                available_bundles=bundle_summaries,
                active_rules=active_rules,
                fired_rule_ids=fired,
            )

    def update_state(
        self,
        request: UpdateCueServiceStateRequest,
        *,
        active_call_id: str | None = None,
    ) -> CueServiceStateResponse:
        with self._lock:
            if request.active_bundle_id is not None:
                if request.active_bundle_id not in self._bundles:
                    raise KeyError(f"Unknown cue bundle id: {request.active_bundle_id}")
                self._active_bundle_id = request.active_bundle_id
            if request.enabled is not None:
                self._enabled = request.enabled
            return self.get_state(active_call_id)

    def reset(self, active_call_id: str | None = None) -> CueServiceStateResponse:
        with self._lock:
            if active_call_id:
                self._fired_by_call.pop(active_call_id, None)
                self._workflow_by_call.pop(active_call_id, None)
            else:
                self._fired_by_call.clear()
                self._workflow_by_call.clear()
            return self.get_state(active_call_id)

    def active_workflow_state(self, active_call_id: str | None = None) -> dict[str, Any] | None:
        """Return a deep copy of the active UIM wire workflowState for ``active_call_id``."""
        with self._lock:
            call_id = self._resolve_call_id(active_call_id)
            wf = self._workflow_by_call.get(call_id)
            return copy.deepcopy(wf) if wf is not None else None

    def _active_workflow_guidances(self, conversation_id: str) -> list[dict[str, Any]]:
        with self._lock:
            wf = self._workflow_by_call.get(conversation_id)
            if isinstance(wf, Mapping) and str(wf.get("state") or "").upper() == "RUNNING":
                return [workflow_guidance(wf)]
            return []

    def trigger_rule(
        self,
        rule_id: str,
        *,
        conversation_id: str | None = None,
        provider_conversation_name: str | None = None,
    ) -> list[str]:
        """Manually fire a specific rule in the active bundle (click-to-fire safety net)."""
        with self._lock:
            bundle = self._bundles.get(self._active_bundle_id)
            if bundle is None:
                raise KeyError("No active cue bundle")
            rule = next((r for r in bundle.rules if r.id == rule_id), None)
            if rule is None:
                raise KeyError(f"Rule {rule_id!r} not found in bundle {bundle.bundle_id!r}")
            call_id = self._resolve_call_id(conversation_id)
            fired = self._fired_by_call.setdefault(call_id, set())
            fired.add(rule.id)
            items = list(rule.emit)
        prov_conv = self._resolve_provider_conversation(provider_conversation_name)
        for item in items:
            self._emit_item(call_id, item, provider_conversation_name=prov_conv)
        return [rule.id]

    def on_transcript(
        self,
        *,
        conversation_id: str,
        speaker: str,
        text: str,
        provider_conversation_name: str | None = None,
    ) -> list[str]:
        """Evaluate incoming live speech-to-text or chat turn against active bundle rules."""
        speaker_lower = speaker.strip().lower()
        with self._lock:
            if not self._enabled:
                return []
            bundle = self._bundles.get(self._active_bundle_id)
            if bundle is None:
                return []
            fired = self._fired_by_call.setdefault(conversation_id, set())
            matched_rules = []
            for rule in bundle.rules:
                if rule.match.speaker == "reactive":
                    continue
                if rule.match.fire_once and rule.id in fired:
                    continue
                if rule.match.after_rule_id is not None and rule.match.after_rule_id not in fired:
                    continue
                if rule.match.speaker == "caller" and speaker_lower not in _CALLER_ROLES:
                    continue
                if rule.match.speaker == "agent" and speaker_lower not in _AGENT_ROLES:
                    continue
                if not rule.match.matches_text(text):
                    continue
                fired.add(rule.id)
                matched_rules.append(rule)

        if not matched_rules:
            return []

        prov_conv = self._resolve_provider_conversation(provider_conversation_name)
        triggered_ids: list[str] = []
        for rule in matched_rules:
            triggered_ids.append(rule.id)
            for item in rule.emit:
                self._emit_item(conversation_id, item, provider_conversation_name=prov_conv)
        return triggered_ids

    def on_reactive_inquiry(
        self,
        *,
        conversation_id: str,
        question: str,
        operation_id: str | None = None,
        provider_conversation_name: str | None = None,
    ) -> list[str]:
        """Evaluate an agent's reactive Companion inquiry against authored reactive cues.

        Returns matched rule IDs. When empty, callers with a live provider
        (``COMPANION_PROVIDER=dialogflow`` + ``AssistSource = "cues"``) fall
        through to live ``:analyzeContent`` so off-script questions are answered live.
        """
        with self._lock:
            if not self._enabled:
                return []
            bundle = self._bundles.get(self._active_bundle_id)
            if bundle is None:
                return []
            fired = self._fired_by_call.setdefault(conversation_id, set())
            matched_rules = []
            for rule in bundle.rules:
                if rule.match.speaker not in ("reactive", "any"):
                    continue
                if rule.match.fire_once and rule.id in fired:
                    continue
                if rule.match.after_rule_id is not None and rule.match.after_rule_id not in fired:
                    continue
                if not rule.match.matches_text(question):
                    continue
                fired.add(rule.id)
                matched_rules.append(rule)

        if not matched_rules:
            return []

        prov_conv = self._resolve_provider_conversation(provider_conversation_name)
        triggered_ids: list[str] = []
        for rule in matched_rules:
            triggered_ids.append(rule.id)
            for item in rule.emit:
                self._emit_item(
                    conversation_id,
                    item,
                    provider_conversation_name=prov_conv,
                    operation_id=operation_id,
                )
        return triggered_ids

    def on_published_record(self, record: StoredEventRecord) -> None:
        """Hook for CallEventBroadcaster to evaluate committed transcript events."""
        payload = record.envelope.payload
        if payload.type == "human_message":
            try:
                self.on_transcript(
                    conversation_id=record.conversation_id,
                    speaker=payload.author_role,
                    text=payload.text,
                )
            except Exception:
                LOG.exception("LiveCueService failed while evaluating transcript record")

    def _emit_item(
        self,
        conversation_id: str,
        item: CueEmitItem,
        *,
        provider_conversation_name: str | None = None,
        operation_id: str | None = None,
    ) -> None:
        log = self._event_log_factory(conversation_id)
        data = item.payload

        if item.kind == "guidance.upsert":
            self._emit_guidance(conversation_id, log, data, provider_conversation_name)
        elif item.kind == "workflow.update":
            self._emit_workflow(conversation_id, log, data, provider_conversation_name)
        elif item.kind == "tool.execution":
            self._emit_tool_execution(conversation_id, log, data, provider_conversation_name)
        elif item.kind == "reactive.answer":
            self._emit_reactive_answer(
                log, data, provider_conversation_name, operation_id=operation_id
            )

    def _emit_reactive_answer(
        self,
        log: EventLog,
        data: dict[str, Any],
        provider_conversation_name: str | None,
        *,
        operation_id: str | None = None,
    ) -> None:
        answer_text = str(data.get("answer") or data.get("text") or "Here is the requested policy information.")
        msg_id = str(data.get("message_id") or f"cue-reactive-{uuid.uuid4().hex[:8]}")
        parts: list[MessagePart] = [TextPart(text=answer_text)]
        sources_raw = data.get("knowledge_sources") or data.get("sources") or []
        for src in sources_raw:
            if isinstance(src, dict) and src.get("title"):
                snippets = src.get("snippets") or []
                snippet = str(snippets[0]) if snippets else None
                parts.append(
                    CitationPart(
                        title=str(src["title"]),
                        uri=src.get("uri"),
                        snippet=snippet,
                        source_kind=src.get("source_kind", "document"),
                    )
                )

        stored = log.append(
            "message.upsert",
            CompanionMessageEventPayload(
                message_id=msg_id,
                parts=parts,
                operation_id=operation_id,
            ),
        )
        if operation_id:
            log.append(
                "operation.update",
                OperationUpdateEventPayload(
                    operation_id=operation_id,
                    state="completed",
                ),
            )
        if self._uim_notifier is not None and provider_conversation_name:
            self._build_and_schedule_uim_suggestion(
                conversation=provider_conversation_name,
                record_id=f"cue-reactive-{stored.sequence}",
                companion_suggestion={
                    "reactiveResponse": {
                        "response": answer_text,
                    }
                },
            )

    def _emit_guidance(
        self,
        conversation_id: str,
        log: EventLog,
        data: dict[str, Any],
        provider_conversation_name: str | None,
    ) -> None:
        guidance_id = str(data.get("guidance_id") or f"cue-guidance-{uuid.uuid4().hex[:8]}")
        coaching_title, coaching_text, coaching_reply = extract_beat_coaching(data)
        title = str(data.get("title") or coaching_title or "Proactive Guidance")

        reply_raw = data.get("suggested_reply")
        if reply_raw is None and coaching_reply:
            reply_raw = coaching_reply
        if reply_raw is None:
            fallback_replies = effective_cue_replies(data)
            if fallback_replies:
                reply_raw = fallback_replies[0]
        if isinstance(reply_raw, str) and reply_raw.strip():
            reply_raw = {"text": reply_raw, "confidence": data.get("confidence")}
        suggested_reply = (
            SuggestedReplyPayload(
                text=str(reply_raw["text"]),
                confidence=reply_raw.get("confidence"),
            )
            if isinstance(reply_raw, dict) and reply_raw.get("text")
            else None
        )

        action_raw = data.get("suggested_action")
        if action_raw is None and coaching_text:
            action_raw = coaching_text
        if isinstance(action_raw, str) and action_raw.strip():
            action_raw = {"guideline": action_raw}
        suggested_action = (
            SuggestedActionPayload(
                guideline=str(action_raw["guideline"]),
                state=action_raw.get("state", "ACTIVE"),
            )
            if isinstance(action_raw, dict) and action_raw.get("guideline")
            else None
        )

        source_raw = data.get("instruction_source")
        instruction_source = (
            InstructionSourcePayload(
                condition=source_raw.get("condition"),
                actions=list(source_raw.get("actions", [])),
                playbook_name=source_raw.get("playbook_name"),
                rule_id=source_raw.get("rule_id"),
            )
            if isinstance(source_raw, dict)
            else None
        )

        sources_raw = data.get("knowledge_sources") or data.get("sources") or []
        knowledge_sources = [
            KnowledgeSourcePayload(
                title=str(k["title"]),
                uri=k.get("uri"),
                source_kind=k.get("source_kind", "document"),
                snippets=list(k.get("snippets", [])),
            )
            for k in sources_raw
            if isinstance(k, dict) and k.get("title")
        ]

        payload = ProactiveGuidanceEventPayload(
            guidance_id=guidance_id,
            title=title,
            suggested_reply=suggested_reply,
            suggested_action=suggested_action,
            instruction_source=instruction_source,
            knowledge_sources=knowledge_sources,
        )
        stored = log.append("companion.surface.upsert", payload)
        self._relay_uim_guidance(
            conversation_id,
            provider_conversation_name,
            payload,
            sequence=stored.sequence,
        )

    def _emit_workflow(
        self,
        conversation_id: str,
        log: EventLog,
        data: dict[str, Any],
        provider_conversation_name: str | None,
    ) -> None:
        wire_conv = provider_conversation_name or f"projects/cymbal-demo/locations/us/conversations/{conversation_id}"
        nested_wf = data.get("workflow_state")
        raw_wf: Mapping[str, Any] = nested_wf if isinstance(nested_wf, Mapping) else data
        built_wire = build_wire_workflow_state(raw_wf, wire_conv)
        with self._lock:
            prev_wf = self._workflow_by_call.get(conversation_id)
            merged_wire = merge_persisted_workflow(prev_wf, built_wire)
            self._workflow_by_call[conversation_id] = merged_wire

        wf_payload = wire_workflow_to_event_payload(
            merged_wire,
            raw_wf=raw_wf,
            run_id=str(data.get("run_id") or f"{conversation_id}:cue"),
        )
        stored = log.append(
            "workflow.update",
            WorkflowStateEventPayload(workflow=wf_payload),
        )
        if self._uim_notifier is not None and provider_conversation_name:
            record_id = f"cue-wf-{wf_payload.workflow_id}-{stored.sequence}"
            beat_input: dict[str, Any] = {
                **data,
                "title": str(data.get("title") or wf_payload.workflow_display_name),
                "workflow_state": merged_wire,
            }
            envelope = beat_guidance_payload(
                beat_input,
                provider_conversation_name,
                answer_record=f"{provider_conversation_name}/answerRecords/{record_id}",
            )
            cleaned = inject_active_workflow_guidances(
                envelope, [], preserve_on_topic_pivot=True
            )
            self._schedule_uim_relay(
                conversation=provider_conversation_name,
                data_json=json.dumps(cleaned),
                message_id=record_id,
            )

    def _emit_tool_execution(
        self,
        conversation_id: str,
        log: EventLog,
        data: dict[str, Any],
        provider_conversation_name: str | None,
    ) -> None:
        exec_id = str(
            data.get("execution_id") or data.get("tool_call_id") or f"cue-exec-{uuid.uuid4().hex[:8]}"
        )
        display_name = str(data.get("display_name", "Tool Action"))
        state = data.get("state", "NEEDS_CONFIRMATION")
        param_summary = {
            str(k): str(v)
            for k, v in (data.get("parameter_summary") or data.get("parameters") or {}).items()
        }
        review_params = {
            str(k): str(v)
            for k, v in (data.get("review_parameters") or data.get("parameters") or {}).items()
        }
        confirmation_prompt = data.get("confirmation_prompt")
        exec_payload = ToolExecutionRecordPayload(
            execution_id=exec_id,
            display_name=display_name,
            tool=str(data.get("tool") or data.get("tool_name") or ""),
            action=str(data.get("action", "")),
            state=state,
            tool_description=data.get("tool_description"),
            parameter_summary=param_summary,
            review_parameters=review_params,
            result_preview=data.get("result_preview"),
            result_receipt=data.get("result_receipt"),
            confirmation_prompt=confirmation_prompt,
            executed_at=datetime.now(tz=UTC) if state in ("COMPLETED", "FAILED") else None,
        )
        stored = log.append(
            "tool.execution",
            ToolExecutionEventPayload(execution=exec_payload),
        )
        if state == "NEEDS_CONFIRMATION":
            gate_payload = GatePendingEventPayload(
                gate=ConfirmationGatePayload(
                    id=f"gate-{exec_id}",
                    gate_id=f"gate-{exec_id}",
                    execution_id=exec_id,
                    action_description=confirmation_prompt or display_name,
                    parameter_summary=param_summary,
                    risk_level="MEDIUM",
                    status="PENDING",
                    timestamp=datetime.now(tz=UTC),
                )
            )
            log.append("gate.pending", gate_payload)
        self._relay_uim_tool(
            conversation_id,
            provider_conversation_name,
            exec_payload,
            sequence=stored.sequence,
        )

    def _seed_workflow_if_missing(
        self,
        call_id: str,
        target_wf_id: str,
        wire_conv: str,
    ) -> dict[str, Any] | None:
        for event in reversed(self._event_log_factory(call_id).replay()):
            if isinstance(event.payload, WorkflowStateEventPayload):
                wf_ev = event.payload.workflow
                if target_wf_id and not same_workflow(target_wf_id, wf_ev.workflow_id):
                    continue
                reconstructed_raw: dict[str, Any] = {
                    "workflow_id": wf_ev.workflow_id,
                    "display_name": wf_ev.workflow_display_name,
                    "state": wf_ev.execution_state,
                    "steps": [
                        {
                            "step_id": s.step_id,
                            "title": s.step_title,
                            "description": s.description or "",
                            "state": s.state,
                            "step_type": s.step_type,
                            "suggested_reply": s.suggested_reply or "",
                            "verbatim": s.verbatim,
                            "required_variables": list(s.required_variables),
                        }
                        for s in wf_ev.steps
                    ],
                }
                wire_wf = build_wire_workflow_state(reconstructed_raw, wire_conv)
                wire_wf["stepVariables"] = [
                    {
                        "stepId": s.step_id,
                        "variables": [
                            {"variable": {"name": k}, "value": v}
                            for k, v in s.collected_variables.items()
                        ],
                    }
                    for s in wf_ev.steps
                    if s.collected_variables
                ]
                return wire_wf

        ordered_bundles = []
        active = self._bundles.get(self._active_bundle_id)
        if active is not None:
            ordered_bundles.append(active)
        ordered_bundles.extend(b for bid, b in self._bundles.items() if bid != self._active_bundle_id)
        for bundle in ordered_bundles:
            for rule in bundle.rules:
                for item in rule.emit:
                    if item.kind != "workflow.update":
                        continue
                    nested = item.payload.get("workflow_state")
                    raw_wf: Mapping[str, Any] = nested if isinstance(nested, Mapping) else item.payload
                    candidate_id = str(
                        raw_wf.get("workflow_id") or raw_wf.get("id") or raw_wf.get("workflow") or ""
                    )
                    if not target_wf_id or (candidate_id and same_workflow(target_wf_id, candidate_id)):
                        return build_wire_workflow_state(raw_wf, wire_conv)
        return None

    def apply_workflow_action(
        self,
        conversation_id: str | None,
        action_input: Mapping[str, Any],
        *,
        provider_conversation_name: str | None = None,
    ) -> dict[str, Any]:
        """Apply an interactive workflow action on the active call and emit SSE + UIM updates."""
        call_id = self._resolve_call_id(conversation_id)
        prov_conv = self._resolve_provider_conversation(provider_conversation_name)
        wire_conv = prov_conv or f"projects/cymbal-demo/locations/us/conversations/{call_id}"
        target_wf_id = requested_workflow(action_input)
        with self._lock:
            current = self._workflow_by_call.get(call_id)
            if current is None:
                current = self._seed_workflow_if_missing(call_id, target_wf_id, wire_conv)
            if current is None and not target_wf_id:
                raise WorkflowTransitionError("No active workflow is running on this call")
            updated = reduce_replay_workflow_action(
                {"workflow_state": current or {}}, action_input
            )
            self._workflow_by_call[call_id] = updated

        log = self._event_log_factory(call_id)
        wf_payload = wire_workflow_to_event_payload(updated, run_id=f"{call_id}:cue")
        stored = log.append("workflow.update", WorkflowStateEventPayload(workflow=wf_payload))

        wf_card = workflow_guidance(updated)
        wire_conv = prov_conv or f"projects/cymbal-demo/locations/us/conversations/{call_id}"
        digest = sha256(json.dumps(updated, sort_keys=True).encode()).hexdigest()[:12]
        answer_record = f"{wire_conv}/answerRecords/cue-wf-{stored.sequence}-{digest}"
        entry = {
            "generateCompanionSuggestionsResponse": {
                "answerRecord": answer_record,
                "suggestionIndex": 0,
                "companionSuggestion": {"guidances": [wf_card]},
            }
        }
        if self._uim_notifier is not None and prov_conv:
            envelope = {
                "conversation": prov_conv,
                "participant": f"{prov_conv}/participants/customer",
                "suggestionResults": [entry],
            }
            self._schedule_uim_relay(
                conversation=prov_conv,
                data_json=json.dumps(envelope),
                message_id=f"cue-wf-action-{stored.sequence}",
            )
        return {"humanAgentSuggestionResults": [entry], "workflowState": updated}

    def local_analyze_content(
        self,
        conversation_id: str | None,
        body: Mapping[str, Any],
        *,
        provider_conversation_name: str | None = None,
    ) -> dict[str, Any]:
        """Resolve local UIM ``:analyzeContent`` requests for workflows, tool confirms, and asks."""
        call_id = self._resolve_call_id(conversation_id)
        prov_conv = self._resolve_provider_conversation(provider_conversation_name)
        companion_in = body.get("companionSuggestionInput") or body.get(
            "companion_suggestion_input"
        )
        if (
            (isinstance(companion_in, Mapping) and isinstance(companion_in.get("workflowState"), Mapping))
            or isinstance(body.get("workflowState"), Mapping)
            or isinstance(body.get("workflow_state"), Mapping)
            or isinstance(body.get("action"), str)
        ):
            return self.apply_workflow_action(
                call_id, body, provider_conversation_name=prov_conv
            )

        local_tool = local_tool_confirmation_reply(body, allow_any_record=self.enabled)
        if local_tool is not None:
            return local_tool

        text_in = body.get("textInput") or body.get("text_input")
        if isinstance(text_in, Mapping) and isinstance(text_in.get("companionQuery"), str):
            matched = self.on_reactive_inquiry(
                conversation_id=call_id,
                question=text_in["companionQuery"],
                provider_conversation_name=prov_conv,
            )
            if matched:
                events = self._event_log_factory(call_id).replay()
                answer_text = ""
                for ev in reversed(events):
                    if isinstance(ev.payload, CompanionMessageEventPayload) and ev.payload.parts:
                        first_part = ev.payload.parts[0]
                        if isinstance(first_part, TextPart):
                            answer_text = first_part.text
                            break
                wire_conv = prov_conv or f"projects/cymbal-demo/locations/us/conversations/{call_id}"
                return {
                    "humanAgentSuggestionResults": [
                        {
                            "generateCompanionSuggestionsResponse": {
                                "answerRecord": f"{wire_conv}/answerRecords/cue-reactive-local",
                                "suggestionIndex": 0,
                                "companionSuggestion": {
                                    "reactiveResponse": {"response": answer_text}
                                },
                            }
                        }
                    ]
                }
        return {"humanAgentSuggestionResults": []}

    def _relay_uim_guidance(
        self,
        conversation_id: str,
        conversation: str | None,
        guidance: ProactiveGuidanceEventPayload,
        *,
        sequence: int,
    ) -> None:
        if self._uim_notifier is None or not conversation:
            return
        instruction: dict[str, Any] = {"displayName": guidance.title}
        if guidance.instruction_source is not None:
            if guidance.instruction_source.condition:
                instruction["condition"] = guidance.instruction_source.condition
            if guidance.instruction_source.actions:
                instruction["actions"] = [
                    {"description": act} for act in guidance.instruction_source.actions
                ]
        guidance_dict: dict[str, Any] = {
            "guidanceId": guidance.guidance_id,
            "title": guidance.title,
            "instructionSource": instruction,
        }
        if guidance.suggested_reply is not None:
            guidance_dict["suggestedReply"] = guidance.suggested_reply.text
        if guidance.suggested_action is not None:
            guidance_dict["suggestedAction"] = guidance.suggested_action.guideline
        if guidance.knowledge_sources:
            guidance_dict["knowledgeSources"] = [
                {
                    "knowledgeArticleTitle": ks.title,
                    "knowledgeSnippet": ks.snippets[0] if ks.snippets else "",
                    **({"knowledgeArticleUrl": ks.uri} if ks.uri else {}),
                }
                for ks in guidance.knowledge_sources
            ]
            guidance_dict["groundingMetadata"] = {
                "groundingChunks": [
                    {
                        "retrievedContext": {
                            "title": ks.title,
                            "text": ks.snippets[0] if ks.snippets else "",
                            **({"uri": ks.uri} if ks.uri else {}),
                        }
                    }
                    for ks in guidance.knowledge_sources
                ]
            }
        self._build_and_schedule_uim_suggestion(
            conversation=conversation,
            record_id=f"cue-guidance-{sequence}",
            companion_suggestion={"guidances": [guidance_dict]},
            active_guidances=self._active_workflow_guidances(conversation_id),
        )

    def _relay_uim_tool(
        self,
        conversation_id: str,
        conversation: str | None,
        tool_exec: ToolExecutionRecordPayload,
        *,
        sequence: int,
    ) -> None:
        if self._uim_notifier is None or not conversation:
            return
        action_slug = (
            tool_exec.action
            or (tool_exec.tool.rsplit("/", 1)[-1] if tool_exec.tool else "")
            or tool_exec.execution_id
        )
        wire_entries = build_wire_tool_calls(
            {
                "tool_call": {
                    "action": action_slug,
                    "tool_display_name": tool_exec.display_name,
                    "state": tool_exec.state,
                    "parameters": dict(tool_exec.parameter_summary),
                    "answer_record": f"{conversation}/answerRecords/local-tool-{action_slug}",
                    **(
                        {"result": tool_exec.result_preview or {"status": "SUCCESS"}}
                        if tool_exec.state in {"COMPLETED", "FAILED"}
                        else {}
                    ),
                }
            },
            conversation,
        )
        is_confirm_gate = tool_exec.state == "NEEDS_CONFIRMATION"
        companion_suggestion: dict[str, Any] = {
            "toolCalls": wire_entries,
            "guidances": (
                [{"toolCalls": wire_entries, "workflowState": {}}]
                if is_confirm_gate
                else []
            ),
        }
        self._build_and_schedule_uim_suggestion(
            conversation=conversation,
            record_id=f"cue-tool-{sequence}",
            companion_suggestion=companion_suggestion,
            active_guidances=(
                [] if is_confirm_gate else self._active_workflow_guidances(conversation_id)
            ),
        )

    def _build_and_schedule_uim_suggestion(
        self,
        *,
        conversation: str,
        record_id: str,
        companion_suggestion: dict[str, Any],
        active_guidances: list[dict[str, Any]] | None = None,
    ) -> None:
        envelope: dict[str, Any] = {
            "conversation": conversation,
            "participant": f"{conversation}/participants/customer",
            "suggestionResults": [
                {
                    "generateCompanionSuggestionsResponse": {
                        "answerRecord": f"{conversation}/answerRecords/{record_id}",
                        "suggestionIndex": 0,
                        "companionSuggestion": companion_suggestion,
                    }
                }
            ],
        }
        if active_guidances:
            envelope = inject_active_workflow_guidances(
                envelope, active_guidances, preserve_on_topic_pivot=True
            )
        self._schedule_uim_relay(
            conversation=conversation,
            data_json=json.dumps(envelope),
            message_id=record_id,
        )

    def _schedule_uim_relay(
        self,
        *,
        conversation: str,
        data_json: str,
        message_id: str,
    ) -> None:
        if self._uim_notifier is None:
            return
        now = datetime.now(tz=UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        notifier = self._uim_notifier

        def _run() -> None:
            asyncio.create_task(
                notifier.relay(
                    "human-agent-assistant-event",
                    conversation=conversation,
                    data=data_json,
                    publish_time=now,
                    message_id=message_id,
                )
            )

        try:
            running_loop = asyncio.get_running_loop()
        except RuntimeError:
            running_loop = None

        target_loop = running_loop or notifier._loop
        if target_loop is None:
            return
        if running_loop is target_loop:
            _run()
        else:
            try:
                target_loop.call_soon_threadsafe(_run)
            except RuntimeError:
                pass
