"""Cached pair facts and Same-Project enforcement for Agent Assist resources."""

from __future__ import annotations

import os
import threading
import time
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from companion_gateway.backplane.assist_lookups import (
    CES_TOOL_RE,
    COMPANION_AGENT_RE,
    CONVERSATION_PROFILE_RE,
    PUBSUB_TOPIC_RE,
    Answer,
    AssistLookups,
    CesToolFacts,
    CompanionFacts,
    ProfileFacts,
    normalize_companion_agent,
    normalize_conversation_profile,
    safe_lookup,
)
from companion_gateway.backplane.readiness_models import READINESS_TTL_SECONDS


class SameProjectViolationError(ValueError):
    """Raised when a Companion Agent or ConversationProfile belongs to a foreign GCP project."""

    def __init__(
        self,
        *,
        field_name: str,
        resource_name: str,
        resource_project: str,
        expected_project: str,
    ) -> None:
        self.field_name = field_name
        self.resource_name = resource_name
        self.resource_project = resource_project
        self.expected_project = expected_project
        msg = (
            f"{field_name} '{resource_name}' is in project '{resource_project}', "
            f"which does not match this console's GCP project '{expected_project}'. "
            f"Migrate or bind a resource in '{expected_project}' (Same-Project Rule)."
        )
        super().__init__(msg)


def expected_cloud_project(env: Mapping[str, str] | None = None) -> str:
    """Return the active console GCP project (`GECX_CLOUD_PROJECT` or `GOOGLE_CLOUD_PROJECT`), if configured."""
    source = env if env is not None else os.environ
    return (
        source.get("GECX_CLOUD_PROJECT")
        or source.get("GOOGLE_CLOUD_PROJECT")
        or source.get("TENANT_GCP_PROJECT_ID")
        or ""
    ).strip()


def validate_same_project_pair(
    *,
    companion_agent_name: str = "",
    conversation_profile: str = "",
    env: Mapping[str, str] | None = None,
) -> None:
    """Enforce the Same-Project rule across `companion_agent_name`, `conversation_profile`, and console project."""
    expected = expected_cloud_project(env)
    comp = normalize_companion_agent(companion_agent_name)
    prof = normalize_conversation_profile(conversation_profile)

    comp_match = COMPANION_AGENT_RE.match(comp) if comp else None
    prof_match = CONVERSATION_PROFILE_RE.match(prof) if prof else None

    if expected:
        if comp_match and comp_match.group("project") != expected:
            raise SameProjectViolationError(
                field_name="companion_agent_name",
                resource_name=comp,
                resource_project=comp_match.group("project"),
                expected_project=expected,
            )
        if prof_match and prof_match.group("project") != expected:
            raise SameProjectViolationError(
                field_name="conversation_profile",
                resource_name=prof,
                resource_project=prof_match.group("project"),
                expected_project=expected,
            )

    if comp_match and prof_match and comp_match.group("project") != prof_match.group("project"):
        raise SameProjectViolationError(
            field_name="conversation_profile",
            resource_name=prof,
            resource_project=prof_match.group("project"),
            expected_project=comp_match.group("project"),
        )


def name_problem(
    name: str,
    pattern: Any,
    kind_label: str,
    *,
    env: Mapping[str, str] | None = None,
) -> tuple[str, str] | None:
    """Validate resource name syntax and Same-Project alignment."""
    if not name:
        return ("missing", f"No {kind_label} is configured.")
    matched = pattern.match(name)
    if not matched:
        return ("wrong", f"'{name}' is not a valid {kind_label} resource name.")
    expected = expected_cloud_project(env)
    project = matched.group("project")
    if expected and project != expected:
        return (
            "wrong",
            f"'{name}' is in project '{project}', which does not match this console's project '{expected}'.",
        )
    return None


@dataclass(frozen=True)
class PairFacts:
    """All remote facts gathered in one readiness pass for `(companion, profile)`."""

    companion: str
    profile: str
    checked_at: float
    profile_answer: Answer[ProfileFacts] | None = None
    companion_answer: Answer[CompanionFacts] | None = None
    ces_apps: dict[str, Answer[dict[str, Any]]] = field(default_factory=dict)
    ces_tools: dict[str, Answer[CesToolFacts]] = field(default_factory=dict)
    topics: dict[str, Answer[dict[str, Any]]] = field(default_factory=dict)
    subscriptions: dict[str, Answer[dict[str, Any]]] = field(default_factory=dict)


class AssistVerdicts:
    """Process-local TTL cache of `(companion_agent, conversation_profile) -> PairFacts`."""

    def __init__(self, *, ttl_seconds: float = READINESS_TTL_SECONDS) -> None:
        self.ttl_seconds = ttl_seconds
        self._lock = threading.Lock()
        self._entries: dict[tuple[str, str], PairFacts] = {}

    def get(self, pair: tuple[str, str]) -> PairFacts | None:
        key = (normalize_companion_agent(pair[0]), normalize_conversation_profile(pair[1]))
        with self._lock:
            facts = self._entries.get(key)
        if facts is None:
            return None
        if time.time() - facts.checked_at >= self.ttl_seconds:
            return None
        return facts

    def put(self, facts: PairFacts) -> None:
        key = (normalize_companion_agent(facts.companion), normalize_conversation_profile(facts.profile))
        with self._lock:
            self._entries[key] = facts

    def invalidate(self, pair: tuple[str, str] | None = None) -> None:
        with self._lock:
            if pair is None:
                self._entries.clear()
            else:
                key = (normalize_companion_agent(pair[0]), normalize_conversation_profile(pair[1]))
                self._entries.pop(key, None)


def gather_pair_facts(
    lookups: AssistLookups,
    companion: str,
    profile: str,
    subscriptions: dict[str, str] | None = None,
) -> PairFacts:
    """Fetch remote Dialogflow/CES/PubSub facts for a `(companion, profile)` pair."""
    comp = normalize_companion_agent(companion)
    prof = normalize_conversation_profile(profile)
    subs_in = subscriptions or {}

    prof_ans: Answer[ProfileFacts] | None = None
    if prof and CONVERSATION_PROFILE_RE.match(prof):
        prof_ans = safe_lookup(lambda: lookups.profile(prof), ProfileFacts.from_json)
        if not comp and prof_ans.found and prof_ans.value and prof_ans.value.companion_agent:
            comp = prof_ans.value.companion_agent

    comp_ans: Answer[CompanionFacts] | None = None
    ces_apps: dict[str, Answer[dict[str, Any]]] = {}
    ces_tools: dict[str, Answer[CesToolFacts]] = {}
    if comp and COMPANION_AGENT_RE.match(comp):
        comp_ans = safe_lookup(lambda: lookups.companion(comp), CompanionFacts.from_json)
        if comp_ans.found and comp_ans.value:
            for app_name in comp_ans.value.referenced_ces_apps():
                ces_apps[app_name] = safe_lookup(
                    lambda n=app_name: lookups.ces_app(n),
                    lambda d: d,
                )
            for tool_name in comp_ans.value.ces_tools:
                if CES_TOOL_RE.match(tool_name):
                    ces_tools[tool_name] = safe_lookup(
                        lambda n=tool_name: lookups.ces_tool(n),
                        CesToolFacts.from_json,
                    )

    topics: dict[str, Answer[dict[str, Any]]] = {}
    if prof_ans and prof_ans.found and prof_ans.value:
        for t in (prof_ans.value.suggestions_topic.topic, prof_ans.value.lifecycle_topic.topic):
            if t and PUBSUB_TOPIC_RE.match(t) and t not in topics:
                topics[t] = safe_lookup(lambda n=t: lookups.topic(n), lambda d: d)

    resolved_subs: dict[str, Answer[dict[str, Any]]] = {}
    for kind, sub_name in subs_in.items():
        if sub_name:
            resolved_subs[kind] = safe_lookup(lambda n=sub_name: lookups.subscription(n), lambda d: d)

    return PairFacts(
        companion=comp,
        profile=prof,
        checked_at=time.time(),
        profile_answer=prof_ans,
        companion_answer=comp_ans,
        ces_apps=ces_apps,
        ces_tools=ces_tools,
        topics=topics,
        subscriptions=resolved_subs,
    )
