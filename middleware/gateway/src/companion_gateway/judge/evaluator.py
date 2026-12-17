"""Asynchronous post-call Gemini QA evaluator (`on_call_ended`)."""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime

from companion_gateway.judge.archive import CallArchiveService
from companion_gateway.judge.models import CallEvaluation, CompletedCallBundle, JudgeFinding

_LOGGER = logging.getLogger(__name__)

ScorerFn = Callable[[CompletedCallBundle], Awaitable[CallEvaluation]]

_JUDGE_SYSTEM_PROMPT = """You are an expert Contact Center QA Judge evaluating a completed Google Agent Assist Companion session.
Grade the session on a 1-5 scale across:
1. guidance_relevance_score: Did Companion surface timely, relevant coaching cards for the caller's turns?
2. grounding_faithfulness_score: Were the surfaced answers and citations faithful to the tool data and knowledge sources without hallucination?
3. tool_accuracy_score: Were domain read/write tools invoked accurately with appropriate human-in-the-loop confirmation?
Return a JSON object matching the CallEvaluation schema."""


class GeminiCallEvaluator:
    """Scores a CompletedCallBundle asynchronously and stores `evaluation` on the call document."""

    def __init__(
        self,
        archive: CallArchiveService,
        *,
        enabled: bool = False,
        project_id: str | None = None,
        location: str = "global",
        model: str = "gemini-3.8-flash",
        scorer: ScorerFn | None = None,
    ) -> None:
        self._archive = archive
        self.enabled = enabled
        self._project_id = project_id
        self._location = "global" if model.startswith(("gemini-3", "gemini-4")) else location
        self._model = model
        self._scorer = scorer

    async def evaluate_and_persist(self, call_id: str) -> CallEvaluation | None:
        """Evaluate `call_id` and persist the result without ever raising into call teardown."""
        try:
            bundle = await asyncio.to_thread(self._archive.get_call, call_id)
            if bundle is None:
                return None
            evaluation = await self._score_bundle(bundle)
            await asyncio.to_thread(self._archive.attach_evaluation, call_id, evaluation)
            return evaluation
        except Exception:
            _LOGGER.warning("judge.evaluation_failed call_id=%s", call_id, exc_info=True)
            return None

    async def _score_bundle(self, bundle: CompletedCallBundle) -> CallEvaluation:
        if self._scorer is not None:
            return await self._scorer(bundle)
        if self._project_id:
            return await asyncio.to_thread(self._score_via_vertex_genai, bundle)
        return self._deterministic_score(bundle)

    def _score_via_vertex_genai(self, bundle: CompletedCallBundle) -> CallEvaluation:
        from google import genai
        from google.genai import types  # type: ignore[import-untyped]

        client = genai.Client(vertexai=True, project=self._project_id, location=self._location)
        payload_json = json.dumps(bundle.model_dump(mode="json", exclude={"evaluation"}), indent=2)
        response = client.models.generate_content(
            model=self._model,
            contents=f"Evaluate this completed Agent Assist call:\n\n{payload_json}",
            config=types.GenerateContentConfig(
                system_instruction=_JUDGE_SYSTEM_PROMPT,
                response_mime_type="application/json",
                response_schema=CallEvaluation,
                temperature=0.0,
            ),
        )
        parsed = CallEvaluation.model_validate_json(response.text or "{}")
        return parsed.model_copy(update={"evaluated_at": datetime.now(UTC), "model": self._model})

    def _deterministic_score(self, bundle: CompletedCallBundle) -> CallEvaluation:
        has_transcript = len(bundle.transcript) > 0
        has_guidance = len(bundle.companion_guidances) > 0
        has_tools = len(bundle.tool_calls) > 0
        guidance_score = 5 if has_guidance else 3
        grounding_score = 5 if (has_guidance or has_tools) else 3
        tool_score = 5 if has_tools else 4
        overall = round((guidance_score + grounding_score + tool_score) / 3)
        findings: list[JudgeFinding] = [
            JudgeFinding(
                category="guidance_relevance",
                severity="pass" if has_guidance else "info",
                observation=(
                    f"Surfaced {len(bundle.companion_guidances)} guidance card(s) across {len(bundle.transcript)} transcript turn(s)."
                    if has_guidance
                    else "Call completed without proactive guidance cards."
                ),
            )
        ]
        return CallEvaluation(
            overall_score=overall,
            guidance_relevance_score=guidance_score,
            grounding_faithfulness_score=grounding_score,
            tool_accuracy_score=tool_score,
            passed=overall >= 4 and has_transcript,
            summary_rationale=(
                f"Evaluated {len(bundle.transcript)} turn(s), {len(bundle.companion_guidances)} guidance card(s), "
                f"and {len(bundle.tool_calls)} tool execution(s)."
            ),
            findings=findings,
            evaluated_at=datetime.now(UTC),
            model=self._model,
        )
