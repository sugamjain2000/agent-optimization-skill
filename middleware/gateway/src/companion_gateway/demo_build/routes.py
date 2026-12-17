"""``GET /api/v1/demo`` — the current build's public descriptor.

Public, unauthenticated, and cacheable: brand, customer card, example
prompts, and the persona come from the checked-in package tree, never from
a live resource — no secret, credential, or ``projects/...`` resource name
ever appears in this response (companion-design-library L2 verification:
``tests/test_package_routes.py``).
"""

from __future__ import annotations

from fastapi import APIRouter, Response
from pydantic import BaseModel, ConfigDict
from pydantic.alias_generators import to_camel

from companion_gateway.demo_build.loader import LoadedDemoBuild

_CACHE_CONTROL = "public, max-age=60"


class _ApiModel(BaseModel):
    model_config = ConfigDict(
        alias_generator=to_camel,
        populate_by_name=True,
        serialize_by_alias=True,
        extra="forbid",
    )


class DemoBrandResponse(_ApiModel):
    display_name: str
    short_name: str
    disclaimer: str


class DemoCustomerCardFieldResponse(_ApiModel):
    label: str
    value: str


class DemoCustomerCardResponse(_ApiModel):
    fields: list[DemoCustomerCardFieldResponse]
    activity: list[str]


class DemoPersonaResponse(_ApiModel):
    name: str
    member_id: str
    plan: str


class DemoCallerScenarioResponse(_ApiModel):
    id: str
    title: str
    opening: str
    details: list[str]


class DemoCallerCharacterResponse(_ApiModel):
    id: str
    name: str
    description: str
    scenarios: list[DemoCallerScenarioResponse]


class DemoDescriptorResponse(_ApiModel):
    id: str
    display_name: str
    brand: DemoBrandResponse
    customer_card: DemoCustomerCardResponse
    example_prompts: list[str]
    # The caller seat's private briefs (companion-design-library invariant
    # 4): characters and scenarios only, no room, profile, or provider
    # binding. See ``frontend/src/hosts/paired/CallerCharacterPicker.tsx``.
    caller_briefs: list[DemoCallerCharacterResponse]
    persona: DemoPersonaResponse
    # The manifest's package-relative recording path (companion-design-library
    # L6), e.g. "recordings/declined-card.json" — the guided host fetches
    # this package descriptor first, then loads
    # ``/demo-recordings/{golden}`` as a static asset for its click-through.
    golden: str | None


def _descriptor(package: LoadedDemoBuild) -> DemoDescriptorResponse:
    return DemoDescriptorResponse(
        id=package.id,
        display_name=package.manifest.display_name,
        brand=DemoBrandResponse(
            display_name=package.brand.display_name,
            short_name=package.brand.short_name,
            disclaimer=package.brand.disclaimer,
        ),
        customer_card=DemoCustomerCardResponse(
            fields=[
                DemoCustomerCardFieldResponse(label=field.label, value=field.value)
                for field in package.customer_card.fields
            ],
            activity=list(package.customer_card.activity),
        ),
        example_prompts=list(package.example_prompts),
        caller_briefs=[
            DemoCallerCharacterResponse(
                id=character.id,
                name=character.name,
                description=character.description,
                scenarios=[
                    DemoCallerScenarioResponse(
                        id=scenario.id,
                        title=scenario.title,
                        opening=scenario.opening,
                        details=list(scenario.details),
                    )
                    for scenario in character.scenarios
                ],
            )
            for character in package.caller_briefs.characters
        ],
        golden=package.manifest.golden,
        persona=DemoPersonaResponse(
            name=package.manifest.persona.name,
            member_id=package.manifest.persona.member_id,
            plan=package.manifest.persona.plan,
        ),
    )


def build_demo_router(package: LoadedDemoBuild) -> APIRouter:
    router = APIRouter(prefix="/api/v1", tags=["demo"])

    @router.get("/demo", response_model=DemoDescriptorResponse)
    async def get_package(response: Response) -> DemoDescriptorResponse:
        response.headers["Cache-Control"] = _CACHE_CONTROL
        return _descriptor(package)

    return router
