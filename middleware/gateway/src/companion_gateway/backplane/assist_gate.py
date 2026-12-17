"""Runtime AssistGate and AssistContext for Agent Assist readiness & translation inspection."""

from __future__ import annotations

from dataclasses import dataclass, field

from companion_gateway.backplane.assist_facts import AssistVerdicts, PairFacts, gather_pair_facts
from companion_gateway.backplane.assist_lookups import (
    AssistLookups,
    OfflineAssistLookups,
    ProfileFacts,
    normalize_companion_agent,
    normalize_conversation_profile,
)
from companion_gateway.backplane.runtime_profile import RuntimeProfileStore


@dataclass(frozen=True)
class AssistBinding:
    companion: str = ""
    profile: str = ""


@dataclass
class AssistContext:
    lookups: AssistLookups = field(default_factory=OfflineAssistLookups)
    verdicts: AssistVerdicts = field(default_factory=AssistVerdicts)
    origin: str = ""
    push_account: str = ""
    subscriptions: dict[str, str] = field(default_factory=dict)
    companion_tools_enabled: bool = False
    bidi_streaming_assist: bool = True


class AssistGate:
    """Caches and inspects `(companion_agent, conversation_profile)` facts for the active runtime profile."""

    def __init__(
        self,
        store: RuntimeProfileStore,
        assist: AssistContext | None = None,
    ) -> None:
        self.store = store
        self.assist = assist or AssistContext()

    def active_binding(self) -> AssistBinding:
        record = self.store.get_active()
        return AssistBinding(
            companion=normalize_companion_agent(record.companion_agent_name),
            profile=normalize_conversation_profile(record.conversation_profile),
        )

    def inspect_binding(
        self,
        binding: AssistBinding | None = None,
        *,
        fresh: bool = False,
    ) -> PairFacts | None:
        resolved = binding or self.active_binding()
        if not resolved.companion and not resolved.profile:
            return None
        key = (resolved.companion, resolved.profile)
        if not fresh:
            cached = self.assist.verdicts.get(key)
            if cached is not None:
                return cached
        facts = gather_pair_facts(
            self.assist.lookups,
            resolved.companion,
            resolved.profile,
            self.assist.subscriptions,
        )
        self.assist.verdicts.put(facts)
        return facts

    def active_profile_facts(self, *, fresh: bool = False) -> ProfileFacts | None:
        pair = self.inspect_binding(fresh=fresh)
        if pair and pair.profile_answer and pair.profile_answer.found:
            return pair.profile_answer.value
        return None
