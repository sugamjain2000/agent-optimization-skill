"""Strict contracts for the companion's tool operations (REQ-C3).

Ports ``optum-financial-aa-pilot/backend/companion_tools/models.py``. The
pilot's request/response shapes ride unchanged — CES's OpenAPI tool
definitions and the model's trained tool-calling behavior are keyed to
these field names — but the multi-tenant ``MemberDirectory`` (per-scope
lookup, lobby-seat ``presentation_assignments``, tester role-play briefs)
collapses to a flat member-id lookup: this console runs one room with at
most one live call, so there is no second tenant to isolate from and no
lobby picker to feed. ``WorkflowStatePayload`` / ``WorkflowStepPayload``
are NOT redefined here — they already exist in ``companion_gateway.events.models``
(the kit's own wire contract) and ``CompanionToolService`` composes those
directly.

Wire format is snake_case throughout, matching the pilot's OpenAPI schema
and CES's tool-calling convention — unlike the browser-facing
``companion_gateway.events``/``companion_gateway.calls`` models, nothing here uses the
camelCase ``ApiModel`` alias generator.
"""

from __future__ import annotations

import re
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

_SERVICE_ACCOUNT_EMAIL = re.compile(
    r"^[a-z][a-z0-9-]{2,62}@[a-z0-9][a-z0-9.-]{1,220}\.iam\.gserviceaccount\.com$"
)

# The model-chosen lookup key (the agent/companion states it), validated as a
# strict store-lookup argument that is never interpolated into a path. "OF"
# stands for the demo's fictional "Optum Financial"-shaped account; nothing
# here names a real member.
MEMBER_ID_PATTERN = r"^[A-Z]{2}-[0-9]{5}$"
SUBJECT_REF_PATTERN = r"^[a-z]+[a-z0-9-]*$"

ToolStatus = Literal["ok", "not_found", "not_available"]
ItemKind = Literal["fact", "trend", "recommendation", "unavailable"]
JsonScalar = str | int | float | bool | None


class CompanionToolError(Exception):
    """Privacy-safe client failure without payload or resource details.

    Mirrors ``companion_gateway.provider_events.models.ProviderIngressError`` — the
    companion tool boundary is machine-to-machine like provider ingress, not
    a browser boundary, so it gets the same flat status/code/message shape
    rather than the calls/kit family's cookie- and CORS-aware error model.
    """

    def __init__(self, status_code: int, code: str, message: str) -> None:
        super().__init__(f"companion tool error {status_code}: {code}")
        self.status_code = status_code
        self.code = code
        self.message = message


class CompanionToolsConfiguration(BaseModel):
    """Frozen deployment identity for the companion tool OIDC gate.

    ``audience`` is NOT validated as an HTTPS URL. CES's own "audience"
    setting for a tool app is an opaque string it echoes verbatim into the
    ID token's ``aud`` claim — Cloud Run's default gives a full
    ``https://...`` service URL, but a scoped tunnel ingress (this repo's
    dev setup, see ``docs/specs/live-portal-spec.md``'s "dev ingress, as built")
    is configured with a bare hostname instead
    (``gecx-aa.losoapps.com``). The verifier must accept whatever exact
    string CES was configured with; only its shape as a byte-for-byte
    match matters, not a scheme.
    """

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    audience: str = Field(min_length=1, max_length=2_048)
    service_account_email: str = Field(min_length=1, max_length=254)

    @field_validator("audience")
    @classmethod
    def validate_audience(cls, value: str) -> str:
        if value != value.strip() or "\n" in value or "\r" in value:
            raise ValueError("companion tool audience must not carry surrounding or embedded whitespace")
        return value

    @field_validator("service_account_email")
    @classmethod
    def validate_service_account_email(cls, value: str) -> str:
        if _SERVICE_ACCOUNT_EMAIL.fullmatch(value) is None:
            raise ValueError("companion tool principal must be a service account")
        return value


class StrictToolModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ToolRequest(StrictToolModel):
    pass


class MemberContextRequest(ToolRequest):
    member_id: str = Field(pattern=MEMBER_ID_PATTERN, max_length=32)
    # Optional narrowers on the single full-record read: each scopes one
    # domain of the union to a single subject (an item's ``subject_ref``).
    # Absent, the whole record returns.
    card_ref: str | None = Field(default=None, pattern=SUBJECT_REF_PATTERN, max_length=80)
    account_ref: str | None = Field(default=None, pattern=SUBJECT_REF_PATTERN, max_length=80)
    claim_ref: str | None = Field(default=None, pattern=SUBJECT_REF_PATTERN, max_length=80)


class IdentityProbeResponse(StrictToolModel):
    mapped: Literal[True] = True
    session_format: Literal["provider_uuid", "provider_resource"]


class ToolResultLimits(StrictToolModel):
    history_window_days: int = Field(ge=1, le=365)
    record_cap: int = Field(ge=1, le=100)


class ToolResultItem(StrictToolModel):
    item_type: ItemKind
    subject_ref: str = Field(pattern=SUBJECT_REF_PATTERN, max_length=120)
    label: str = Field(min_length=1, max_length=160)
    value: JsonScalar
    source_refs: list[str] = Field(default_factory=list, max_length=20)
    qualification: str | None = Field(default=None, max_length=500)


ContextDomain = Literal["member", "card", "funds", "claim"]


class DomainContext(StrictToolModel):
    status: ToolStatus
    as_of: datetime
    items: list[ToolResultItem] = Field(default_factory=list, max_length=50)
    missing_data: list[str] = Field(default_factory=list, max_length=50)
    agent_action: str | None = Field(default=None, max_length=500)


class MemberContextResult(DomainContext):
    schema_version: Literal["member_context_result_v1"] = "member_context_result_v1"
    limits: ToolResultLimits
    source_refs: list[str] = Field(default_factory=list, max_length=50)
    # The conversation resource name this read is attributed to, when the
    # session could be resolved to the current live call. None when it
    # couldn't ($context.session_id is a constant placeholder on the CXAS
    # sandbox transport — UIM-13); never fails the read either way.
    call_ref: str | None = Field(default=None, max_length=500)


class MemberSecondaryIds(StrictToolModel):
    """Identifiers a live agent would also key on, for sub-record filters.

    None of these are verification gates: the lookup is member-id only.
    """

    card_last4: str | None = Field(default=None, pattern=r"^[0-9]{4}$")
    # A human-readable card reference for the reissue preview
    # (``OrderNewCardPreview.card_ref``), distinct from the card domain's own
    # ``subject_ref`` — unconstrained by the lowercase subject-ref pattern,
    # since it's display text drawn straight through to the agent, not a
    # lookup key (REQ-DC3, REQ-CR2).
    card_ref: str | None = Field(default=None, max_length=120)
    account_ref: str | None = Field(default=None, pattern=SUBJECT_REF_PATTERN, max_length=80)
    claim_ref: str | None = Field(default=None, pattern=SUBJECT_REF_PATTERN, max_length=80)


class SyntheticCase(StrictToolModel):
    """One prior case on a member's synthetic history.

    Fabricated case rows so ``find_duplicate_cases`` can surface a plausible
    match against a wrap-up summary. Preview-only: nothing is ever merged.
    ``keywords`` are the lowercase topic tokens matched against the summary.
    """

    case_ref: str = Field(pattern=SUBJECT_REF_PATTERN, max_length=80)
    summary: str = Field(min_length=1, max_length=500)
    keywords: list[str] = Field(default_factory=list, max_length=20)
    status: str = Field(min_length=1, max_length=80)


class MemberRecord(StrictToolModel):
    member_id: str = Field(pattern=MEMBER_ID_PATTERN, max_length=32)
    profile_id: str = Field(pattern=SUBJECT_REF_PATTERN, max_length=80)
    account_type: Literal["HSA", "FSA"]
    secondary_ids: MemberSecondaryIds = Field(default_factory=MemberSecondaryIds)
    contexts: dict[ContextDomain, DomainContext]
    # order_new_card pre-fills from this; find_duplicate_cases matches
    # against case_history. Both default empty so records that don't
    # exercise those verbs stay terse.
    address_on_file: str | None = Field(default=None, max_length=200)
    case_history: list[SyntheticCase] = Field(default_factory=list, max_length=20)

    @model_validator(mode="after")
    def require_every_context_domain(self) -> MemberRecord:
        required: set[ContextDomain] = {"member", "card", "funds", "claim"}
        if set(self.contexts) != required:
            raise ValueError("member record must define member, card, funds, and claim context")
        return self

    def _context(self, domain: ContextDomain, *, sub_ref: str | None) -> DomainContext:
        base = self.contexts[domain]
        if sub_ref is None:
            return base
        filtered = [item for item in base.items if item.subject_ref == sub_ref]
        if not filtered:
            return DomainContext(status="not_found", as_of=base.as_of)
        return base.model_copy(update={"items": filtered})

    def full_context(
        self,
        *,
        card_ref: str | None = None,
        account_ref: str | None = None,
        claim_ref: str | None = None,
    ) -> DomainContext:
        """Compose the whole bounded record as one context (the union read).

        The member domain anchors both ``status`` and ``agent_action`` and
        always rides in full; card/funds/claim each honor their optional
        sub-ref filter. Items concatenate member -> card -> funds -> claim.
        """
        member = self.contexts["member"]
        domains = (
            member,
            self._context("card", sub_ref=card_ref),
            self._context("funds", sub_ref=account_ref),
            self._context("claim", sub_ref=claim_ref),
        )
        return DomainContext(
            status=member.status,
            as_of=max(domain.as_of for domain in domains),
            items=[item for domain in domains for item in domain.items],
            missing_data=list(dict.fromkeys(entry for domain in domains for entry in domain.missing_data)),
            agent_action=member.agent_action,
        )


class MemberDirectory(StrictToolModel):
    members: list[MemberRecord] = Field(min_length=0, max_length=50)

    @model_validator(mode="after")
    def require_unique_members(self) -> MemberDirectory:
        member_ids = [member.member_id for member in self.members]
        profile_ids = [member.profile_id for member in self.members]
        if len(member_ids) != len(set(member_ids)):
            raise ValueError("member ids must be unique")
        if len(profile_ids) != len(set(profile_ids)):
            raise ValueError("member profile ids must be unique")
        return self

    def for_member(self, member_id: str) -> MemberRecord | None:
        return next((member for member in self.members if member.member_id == member_id), None)


# --- The two net-new preview-only verbs -------------------------------------


class FindDuplicateCasesRequest(ToolRequest):
    member_id: str = Field(pattern=MEMBER_ID_PATTERN, max_length=32)
    summary: str = Field(min_length=1, max_length=4_000)


class DuplicateCaseMatch(StrictToolModel):
    case_ref: str = Field(pattern=SUBJECT_REF_PATTERN, max_length=80)
    summary: str = Field(min_length=1, max_length=500)
    status: str = Field(min_length=1, max_length=80)


class DuplicateCaseResult(StrictToolModel):
    schema_version: Literal["duplicate_case_result_v1"] = "duplicate_case_result_v1"
    matches: list[DuplicateCaseMatch] = Field(default_factory=list, max_length=20)
    # Structural guarantee: this verb never merges or writes; it only surfaces.
    preview_only: Literal[True] = True


class OrderNewCardRequest(ToolRequest):
    member_id: str = Field(pattern=MEMBER_ID_PATTERN, max_length=32)
    approval_reference: str | None = Field(default=None, max_length=120)


class OrderNewCardPreview(StrictToolModel):
    """A pre-filled, preview-only reissue action.

    The model assembles the payload from the record; the agent reviews and
    clicks. ``status`` is fixed ``preview`` — nothing writes to a system of
    record. An unknown member still previews, with empty pre-fills, rather
    than erroring.
    """

    schema_version: Literal["order_new_card_preview_v1"] = "order_new_card_preview_v1"
    status: Literal["preview"] = "preview"
    member_id: str = Field(pattern=MEMBER_ID_PATTERN, max_length=32)
    card_ref: str | None = Field(default=None, max_length=120)
    reason: str = Field(min_length=1, max_length=200)
    address_on_file: str | None = Field(default=None, max_length=200)
