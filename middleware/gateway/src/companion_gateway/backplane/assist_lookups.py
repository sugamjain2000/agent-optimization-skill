"""Dialogflow v2beta1, CES v1beta, and Pub/Sub lookup helpers and typed facts for Companion binding."""

from __future__ import annotations

import json
import os
import re
import ssl
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Any, Literal, Protocol
from urllib.parse import unquote, urlsplit

import certifi
import httpx

CES_BASE = "https://ces.googleapis.com"
DIALOGFLOW_V2BETA1_BASE = "https://dialogflow.googleapis.com/v2beta1"
PUBSUB_HOST = "pubsub.googleapis.com"

PROJECT_ID_RE = r"[a-z][a-z0-9-]{4,29}(?::[a-z][a-z0-9-]{1,29})?|[a-zA-Z0-9._-]+"
LOCATION_ID_RE = r"[a-z0-9-]+"
RESOURCE_TAIL_RE = r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}"

COMPANION_AGENT_V2_RE = re.compile(
    rf"^projects/(?P<project>{PROJECT_ID_RE})/locations/(?P<location>{LOCATION_ID_RE})/companionAgents/(?P<app_id>{RESOURCE_TAIL_RE})$"
)
COMPANION_AGENT_RE = re.compile(
    rf"^projects/(?P<project>{PROJECT_ID_RE})/locations/(?P<location>{LOCATION_ID_RE})/(?:companionAgents|apps)/(?P<app_id>{RESOURCE_TAIL_RE})$"
)
CONVERSATION_PROFILE_RE = re.compile(
    rf"^projects/(?P<project>{PROJECT_ID_RE})/locations/(?P<location>{LOCATION_ID_RE})/conversationProfiles/(?P<profile_id>{RESOURCE_TAIL_RE})$"
)
CES_APP_RE = re.compile(
    rf"^projects/(?P<project>{PROJECT_ID_RE})/locations/(?P<location>{LOCATION_ID_RE})/apps/(?P<app_id>{RESOURCE_TAIL_RE})$"
)
CES_TOOL_RE = re.compile(
    rf"^(projects/(?P<project>{PROJECT_ID_RE})/locations/(?P<location>{LOCATION_ID_RE})/apps/(?P<app_id>{RESOURCE_TAIL_RE}))/tools/(?P<tool_id>{RESOURCE_TAIL_RE})$"
)
PUBSUB_TOPIC_RE = re.compile(
    rf"^projects/(?P<project>{PROJECT_ID_RE})/topics/(?P<topic>[A-Za-z][A-Za-z0-9._+%~-]{{2,254}})$"
)

_EMBEDDED_COMPANION = re.compile(
    rf"projects/{PROJECT_ID_RE}/locations/{LOCATION_ID_RE}/(?:companionAgents|apps)/{RESOURCE_TAIL_RE}"
)
_EMBEDDED_PROFILE = re.compile(
    rf"projects/{PROJECT_ID_RE}/locations/{LOCATION_ID_RE}/conversationProfiles/{RESOURCE_TAIL_RE}"
)


def dialogflow_host(location: str) -> str:
    loc = (location or "global").strip() or "global"
    return "dialogflow.googleapis.com" if loc == "global" else f"{loc}-dialogflow.googleapis.com"


def ces_host(_location: str = "global") -> str:
    return "ces.googleapis.com"


def normalize_companion_agent(value: str) -> str:
    """Normalize a Companion Agent resource name or pasted `agentassist.cloud.google.com` Console URL."""
    raw = (value or "").strip()
    if not raw:
        return ""
    candidate = unquote(urlsplit(raw).path).strip("/") if "://" in raw or raw.startswith("agentassist.") else raw
    if candidate.startswith("agentassist.cloud.google.com/"):
        candidate = candidate.split("/", 1)[1]
    if COMPANION_AGENT_RE.match(candidate):
        return candidate
    found = _EMBEDDED_COMPANION.search(candidate)
    return found.group(0) if found else raw


def normalize_conversation_profile(value: str) -> str:
    """Normalize a ConversationProfile resource name or pasted `agentassist.cloud.google.com` Console URL."""
    raw = (value or "").strip()
    if not raw:
        return ""
    candidate = unquote(urlsplit(raw).path).strip("/") if "://" in raw or raw.startswith("agentassist.") else raw
    if candidate.startswith("agentassist.cloud.google.com/"):
        candidate = candidate.split("/", 1)[1]
    if CONVERSATION_PROFILE_RE.match(candidate):
        return candidate
    found = _EMBEDDED_PROFILE.search(candidate)
    return found.group(0) if found else raw


def is_companion_agent_v2_uri(value: str) -> bool:
    """Return True when `value` uses the canonical `.../companionAgents/{id}` URI."""
    return COMPANION_AGENT_V2_RE.match(normalize_companion_agent(value)) is not None


def parse_companion_agent_name(value: str) -> dict[str, str] | None:
    """Parse `projects/{p}/locations/{l}/companionAgents/{id}` (or legacy `apps/{id}`) into components."""
    normalized = normalize_companion_agent(value)
    match = COMPANION_AGENT_RE.match(normalized)
    if not match:
        return None
    return {
        "project_id": match.group("project"),
        "location": match.group("location"),
        "app_id": match.group("app_id"),
    }


def parse_conversation_profile_name(value: str) -> dict[str, str] | None:
    """Parse `projects/{project}/locations/{location}/conversationProfiles/{id}`."""
    normalized = normalize_conversation_profile(value)
    match = CONVERSATION_PROFILE_RE.match(normalized)
    if not match:
        return None
    return {
        "project_id": match.group("project"),
        "location": match.group("location"),
        "profile_id": match.group("profile_id"),
    }


def extract_companion_agent_from_profile(profile_data: dict[str, Any]) -> str | None:
    """Extract the bound Companion Agent resource name from a Dialogflow v2beta1 ConversationProfile."""
    if not isinstance(profile_data, dict):
        return None

    direct = profile_data.get("companion_agent_name") or profile_data.get("companionAgentName")
    if isinstance(direct, str) and direct.strip():
        return normalize_companion_agent(direct.strip())

    haa = (
        profile_data.get("humanAgentAssistantConfig")
        or profile_data.get("human_agent_assistant_config")
        or {}
    )
    if not isinstance(haa, dict):
        return None

    suggestion = (
        haa.get("humanAgentSuggestionConfig")
        or haa.get("human_agent_suggestion_config")
        or {}
    )
    if isinstance(suggestion, dict):
        v2_companion = suggestion.get("companionAgent") or suggestion.get("companion_agent")
        if isinstance(v2_companion, str) and v2_companion.strip():
            return normalize_companion_agent(v2_companion.strip())

    comp_cfg = haa.get("companionConfig") or haa.get("companion_config") or {}
    if isinstance(comp_cfg, dict):
        alt_companion = comp_cfg.get("companionAgent") or comp_cfg.get("companion_agent")
        if isinstance(alt_companion, str) and alt_companion.strip():
            return normalize_companion_agent(alt_companion.strip())

    configs = (suggestion.get("featureConfigs") or suggestion.get("feature_configs") or []) if isinstance(suggestion, dict) else []
    if not isinstance(configs, list):
        return None

    for fc in configs:
        if not isinstance(fc, dict):
            continue
        model_cfg = fc.get("conversationModelConfig") or fc.get("conversation_model_config") or {}
        if isinstance(model_cfg, dict):
            model = model_cfg.get("model") or model_cfg.get("agent")
            if isinstance(model, str) and model.strip():
                return normalize_companion_agent(model.strip())
    return None


def has_companion_feature(profile_data: dict[str, Any]) -> bool:
    """Return True when the ConversationProfile enables Agent Assist Companion suggestions."""
    if not isinstance(profile_data, dict):
        return False
    if profile_data.get("companion_enabled") is True:
        return True
    if extract_companion_agent_from_profile(profile_data):
        return True
    haa = (
        profile_data.get("humanAgentAssistantConfig")
        or profile_data.get("human_agent_assistant_config")
        or {}
    )
    if not isinstance(haa, dict):
        return False
    suggestion = haa.get("humanAgentSuggestionConfig") or haa.get("human_agent_suggestion_config") or {}
    configs = (suggestion.get("featureConfigs") or suggestion.get("feature_configs") or []) if isinstance(suggestion, dict) else []
    for fc in configs:
        if not isinstance(fc, dict):
            continue
        suggestion_feature = fc.get("suggestionFeature") or fc.get("suggestion_feature") or {}
        feature_type = str(suggestion_feature.get("type", "")).upper()
        if "COMPANION" in feature_type or "AGENT_ASSIST" in feature_type:
            return True
    return False


LookupOutcome = Literal["ready", "missing", "forbidden", "wrong", "unchecked"]


class LookupProblem(Exception):
    """A Google call that returned something other than 200 JSON."""

    def __init__(self, outcome: LookupOutcome, message: str):
        super().__init__(message)
        self.outcome = outcome
        self.message = message


@dataclass(frozen=True)
class Answer[T]:
    outcome: LookupOutcome
    value: T | None = None
    detail: str = ""

    @property
    def found(self) -> bool:
        return self.outcome == "ready" and self.value is not None


@dataclass(frozen=True)
class Topic:
    topic: str = ""
    message_format: str = ""


def _topic(raw: object) -> Topic:
    if not isinstance(raw, dict):
        return Topic()
    return Topic(
        topic=str(raw.get("topic") or "").strip(),
        message_format=str(raw.get("messageFormat") or "").strip(),
    )


@dataclass(frozen=True)
class ProfileFacts:
    """Dialogflow v2beta1 ConversationProfile facts including resolved generators and TranslationContext."""

    name: str
    display_name: str = ""
    companion_agent: str = ""
    has_assist: bool = False
    use_bidi_streaming: bool = False
    stt_model: str = ""
    stt_language: str = ""
    has_summary: bool = False
    has_translation: bool = False
    translation_language: str = ""
    suggestions_topic: Topic = Topic()
    lifecycle_topic: Topic = Topic()
    virtual_agent: str = ""

    @classmethod
    def from_json(cls, raw: dict[str, Any]) -> ProfileFacts:
        assist = raw.get("humanAgentAssistantConfig")
        assist = assist if isinstance(assist, dict) else {}
        suggestion = assist.get("humanAgentSuggestionConfig") or {}
        end_user_suggestion = assist.get("endUserSuggestionConfig") or {}
        companion = extract_companion_agent_from_profile(raw) or ""
        stt = raw.get("sttConfig") or {}
        features = [
            *(suggestion.get("featureConfigs") or []),
            *(end_user_suggestion.get("featureConfigs") or []),
        ]
        generators = [
            str(g or "")
            for g in [*(suggestion.get("generators") or []), *(end_user_suggestion.get("generators") or [])]
        ]
        resolved_gens = [g for g in (raw.get("_resolvedGenerators") or []) if isinstance(g, dict)]
        resolved_by_name = {str(g.get("name") or "").strip(): g for g in resolved_gens if g.get("name")}
        tx_contexts = [
            tc
            for tc in [
                raw.get("translationConfig"),
                assist.get("translationConfig"),
                *((f.get("generatorConfig") or {}).get("translationContext") for f in features if isinstance(f, dict)),
                *(g.get("translationContext") for g in resolved_gens),
            ]
            if isinstance(tc, dict)
        ]

        def _is_tx_gen(gname: str) -> bool:
            return "translat" in gname.lower() or isinstance(
                (resolved_by_name.get(gname.strip()) or {}).get("translationContext"),
                dict,
            )

        summarizes = (
            raw.get("summarization_enabled") is True
            or any(
                (f.get("suggestionFeature") or {}).get("type") == "CONVERSATION_SUMMARIZATION"
                for f in features
                if isinstance(f, dict)
            )
            or any(not _is_tx_gen(g) for g in generators if g)
        )
        translates = (
            bool(tx_contexts)
            or any(
                (f.get("suggestionFeature") or {}).get("type") == "TRANSLATION"
                or _is_tx_gen(str((f.get("generatorConfig") or {}).get("generator") or ""))
                for f in features
                if isinstance(f, dict)
            )
            or any(_is_tx_gen(g) for g in generators if g)
        )
        stt_lang = str(stt.get("languageCode") or raw.get("languageCode") or "").strip()
        tx_keys = (
            "customerLanguageCode",
            "sourceLanguageCode",
            "endUserLanguageCode",
            "languageCode",
            "targetLanguageCode",
        )
        tx_lang = next(
            (
                val
                for tc in tx_contexts
                for key in tx_keys
                if (val := str(tc.get(key) or "").strip()) and not val.lower().startswith("en")
            ),
            stt_lang if translates and stt_lang and not stt_lang.lower().startswith("en") else "",
        )
        suggestions_topic = _topic(
            assist.get("notificationConfig")
            or raw.get("newMessageEventNotificationConfig")
            or raw.get("new_message_event_notification_config")
        )
        lifecycle_topic = _topic(raw.get("notificationConfig"))
        return cls(
            name=str(raw.get("name") or ""),
            display_name=str(raw.get("displayName") or ""),
            companion_agent=companion,
            has_assist=isinstance(raw.get("humanAgentAssistantConfig"), dict) or bool(companion),
            use_bidi_streaming=raw.get("useBidiStreaming") is True,
            stt_model=str(stt.get("model") or ("gemini_asr" if stt.get("useGeminiAsr") is True else "")).strip(),
            stt_language=stt_lang,
            has_summary=summarizes,
            has_translation=translates,
            translation_language=tx_lang,
            suggestions_topic=suggestions_topic,
            lifecycle_topic=lifecycle_topic,
            virtual_agent=str((raw.get("automatedAgentConfig") or {}).get("agent") or ""),
        )


@dataclass(frozen=True)
class CesToolFacts:
    name: str
    url: str = ""

    @classmethod
    def from_json(cls, raw: dict[str, Any]) -> CesToolFacts:
        url = ""
        for kind in ("openApiTool", "pythonFunction", "connectorTool", "dataStoreTool"):
            sub = raw.get(kind)
            if isinstance(sub, dict) and sub.get("url"):
                url = str(sub["url"])
                break
        return cls(name=str(raw.get("name") or ""), url=url)


@dataclass(frozen=True)
class CompanionFacts:
    """Dialogflow v2beta1 CompanionAgent facts."""

    name: str
    display_name: str = ""
    ces_tools: tuple[str, ...] = ()
    ces_agents: tuple[str, ...] = ()
    workflows: tuple[str, ...] = ()
    knowledge_config: bool = False

    @classmethod
    def from_json(cls, raw: dict[str, Any]) -> CompanionFacts:
        tools: list[str] = []
        for entry in raw.get("cesTools") or raw.get("tools") or []:
            if isinstance(entry, str) and entry:
                tools.append(entry)
            elif isinstance(entry, dict) and entry.get("cesTool"):
                tools.append(str(entry["cesTool"]))
            elif isinstance(entry, dict) and entry.get("name"):
                tools.append(str(entry["name"]))
        agents: list[str] = []
        for entry in raw.get("cesAgents") or raw.get("subAgents") or []:
            if isinstance(entry, str) and entry:
                agents.append(entry)
            elif isinstance(entry, dict) and entry.get("cesAgent"):
                agents.append(str(entry["cesAgent"]))
        workflows = tuple(
            str(w.get("displayName") or w.get("name") or "") if isinstance(w, dict) else w
            for w in (raw.get("workflows") or [])
            if (isinstance(w, dict) and (w.get("displayName") or w.get("name")))
            or (isinstance(w, str) and w)
        )
        return cls(
            name=str(raw.get("name") or ""),
            display_name=str(raw.get("displayName") or ""),
            ces_tools=tuple(tools),
            ces_agents=tuple(agents),
            workflows=workflows,
            knowledge_config=bool(raw.get("knowledgeConfig")),
        )

    def referenced_ces_apps(self) -> tuple[str, ...]:
        seen: dict[str, None] = {}
        for tool in self.ces_tools:
            matched = CES_TOOL_RE.match(tool)
            if matched:
                seen[matched.group(1)] = None
        for agent in self.ces_agents:
            parts = agent.split("/")
            if len(parts) >= 6 and parts[0] == "projects" and parts[2] == "locations" and parts[4] == "apps":
                seen["/".join(parts[:6])] = None
        return tuple(seen)


class AssistLookups(Protocol):
    def profile(self, name: str) -> dict[str, Any]: ...
    def list_profiles(self, project: str, location: str) -> list[dict[str, Any]]: ...
    def companion(self, name: str) -> dict[str, Any]: ...
    def ces_app(self, name: str) -> dict[str, Any]: ...
    def ces_tool(self, name: str) -> dict[str, Any]: ...
    def topic(self, name: str) -> dict[str, Any]: ...
    def subscription(self, name: str) -> dict[str, Any]: ...


class OfflineAssistLookups:
    """No-network fallback used when Google credentials are absent."""

    def _offline(self) -> dict[str, Any]:
        raise LookupProblem("unchecked", "Google credentials are not configured in this environment.")

    def profile(self, name: str) -> dict[str, Any]:
        return self._offline()

    def list_profiles(self, project: str, location: str) -> list[dict[str, Any]]:
        self._offline()
        return []

    def companion(self, name: str) -> dict[str, Any]:
        return self._offline()

    def ces_app(self, name: str) -> dict[str, Any]:
        return self._offline()

    def ces_tool(self, name: str) -> dict[str, Any]:
        return self._offline()

    def topic(self, name: str) -> dict[str, Any]:
        return self._offline()

    def subscription(self, name: str) -> dict[str, Any]:
        return self._offline()


class GoogleAssistLookups:
    """Live Google REST lookups for Dialogflow v2beta1, CES v1beta, and Pub/Sub."""

    def __init__(self, *, timeout_seconds: float = 10.0) -> None:
        self.timeout_seconds = timeout_seconds

    def _token_and_quota(self, fallback_project: str) -> tuple[str, str]:
        try:
            import google.auth
            import google.auth.transport.requests

            creds, default_project = google.auth.default(
                scopes=["https://www.googleapis.com/auth/cloud-platform"]
            )
            creds.refresh(google.auth.transport.requests.Request())  # type: ignore[no-untyped-call]
            quota = (
                getattr(creds, "quota_project_id", None)
                or os.environ.get("GOOGLE_CLOUD_PROJECT")
                or default_project
                or fallback_project
            )
            return str(creds.token), str(quota or fallback_project)
        except Exception as exc:  # noqa: BLE001
            raise LookupProblem("unchecked", f"Google credentials unavailable: {exc}") from exc

    def _get(self, url: str, project: str) -> dict[str, Any]:
        token, quota = self._token_and_quota(project)
        headers = {"Authorization": f"Bearer {token}"}
        if quota:
            headers["x-goog-user-project"] = quota
        req = urllib.request.Request(url, headers=headers)
        ctx = ssl.create_default_context(cafile=certifi.where())
        try:
            with urllib.request.urlopen(req, timeout=self.timeout_seconds, context=ctx) as resp:  # noqa: S310
                body = resp.read().decode("utf-8", errors="replace")
        except urllib.error.HTTPError as exc:
            raw = exc.read().decode("utf-8", errors="replace") if exc.fp is not None else ""
            detail = self._error_message(raw) or f"HTTP {exc.code}"
            if exc.code == 404:
                raise LookupProblem("missing", detail) from exc
            if exc.code in (401, 403):
                raise LookupProblem("forbidden", detail) from exc
            raise LookupProblem("wrong", detail) from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise LookupProblem("unchecked", f"Network error talking to Google: {exc}") from exc
        try:
            parsed = json.loads(body) if body else {}
        except ValueError as exc:
            raise LookupProblem("wrong", "Google returned non-JSON.") from exc
        if not isinstance(parsed, dict):
            raise LookupProblem("wrong", "Google returned an unexpected shape.")
        return parsed

    @staticmethod
    def _error_message(raw: str) -> str:
        try:
            data = json.loads(raw)
        except ValueError:
            return raw.strip()[:200]
        err = data.get("error") if isinstance(data, dict) else None
        if isinstance(err, dict) and err.get("message"):
            return str(err["message"])[:240]
        return raw.strip()[:200]

    @staticmethod
    def _location(name: str) -> str:
        parts = name.split("/")
        return parts[3] if len(parts) >= 4 and parts[2] == "locations" else "global"

    def _dialogflow(self, name: str) -> dict[str, Any]:
        loc = self._location(name)
        return self._get(f"https://{dialogflow_host(loc)}/v2beta1/{name}", name.split("/")[1])

    def profile(self, name: str) -> dict[str, Any]:
        body = self._dialogflow(normalize_conversation_profile(name))
        assist = body.get("humanAgentAssistantConfig")
        assist = assist if isinstance(assist, dict) else {}
        suggestion = assist.get("humanAgentSuggestionConfig") or {}
        end_user_suggestion = assist.get("endUserSuggestionConfig") or {}
        features = [*(suggestion.get("featureConfigs") or []), *(end_user_suggestion.get("featureConfigs") or [])]
        raw_gens = [
            *(suggestion.get("generators") or []),
            *(end_user_suggestion.get("generators") or []),
            *((f.get("generatorConfig") or {}).get("generator") for f in features if isinstance(f, dict)),
        ]
        gen_names = list(
            dict.fromkeys(str(g).strip() for g in raw_gens if str(g or "").strip().startswith("projects/"))
        )
        if gen_names and "_resolvedGenerators" not in body:
            resolved: list[dict[str, Any]] = []
            for gen_name in gen_names[:8]:
                try:
                    gen_doc = self._dialogflow(gen_name)
                    if isinstance(gen_doc, dict) and gen_doc:
                        resolved.append(gen_doc)
                except Exception:  # noqa: BLE001
                    continue
            if resolved:
                body = {**body, "_resolvedGenerators": resolved}
        return body

    def list_profiles(self, project: str, location: str) -> list[dict[str, Any]]:
        host = dialogflow_host(location)
        out: list[dict[str, Any]] = []
        token = ""
        for _ in range(10):
            qs = urllib.parse.urlencode({"pageSize": 100, **({"pageToken": token} if token else {})})
            page = self._get(
                f"https://{host}/v2beta1/projects/{project}/locations/{location}/conversationProfiles?{qs}",
                project,
            )
            items = page.get("conversationProfiles") or []
            if isinstance(items, list):
                out.extend(item for item in items if isinstance(item, dict))
            token = str(page.get("nextPageToken") or "")
            if not token:
                break
        return out

    def companion(self, name: str) -> dict[str, Any]:
        clean = normalize_companion_agent(name)
        if "/apps/" in clean and "/companionAgents/" not in clean:
            return self.ces_app(clean)
        return self._dialogflow(clean)

    def ces_app(self, name: str) -> dict[str, Any]:
        return self._get(f"https://{ces_host(self._location(name))}/v1beta/{name}", name.split("/")[1])

    def ces_tool(self, name: str) -> dict[str, Any]:
        return self._get(f"https://{ces_host(self._location(name))}/v1beta/{name}", name.split("/")[1])

    def topic(self, name: str) -> dict[str, Any]:
        return self._get(f"https://{PUBSUB_HOST}/v1/{name}", name.split("/")[1])

    def subscription(self, name: str) -> dict[str, Any]:
        return self._get(f"https://{PUBSUB_HOST}/v1/{name}", name.split("/")[1])


def safe_lookup[T](call: Any, parse: Any) -> Answer[T]:
    try:
        raw = call()
    except LookupProblem as exc:
        return Answer(exc.outcome, None, exc.message)
    return Answer("ready", parse(raw), "")


async def find_companion_profiles_for_agent(
    companion_agent_name: str,
    token: str | None = None,
    *,
    client: httpx.AsyncClient | None = None,
) -> list[dict[str, Any]]:
    """Query Dialogflow v2beta1 ConversationProfiles in the agent's regional project/location."""
    normalized = normalize_companion_agent(companion_agent_name)
    parsed = parse_companion_agent_name(normalized)
    if parsed is None:
        return []
    if not token and client is None:
        return []

    project_id = parsed["project_id"]
    location = parsed["location"]
    host = dialogflow_host(location)
    url = f"https://{host}/v2beta1/projects/{project_id}/locations/{location}/conversationProfiles"
    headers = {"Authorization": f"Bearer {token}"} if token else {}

    owns_client = client is None
    active_client = client or httpx.AsyncClient(timeout=10.0)
    try:
        resp = await active_client.get(url, headers=headers)
        if resp.status_code != 200:
            return []
        payload = resp.json()
        profiles = payload.get("conversationProfiles", [])
        if not isinstance(profiles, list):
            return []
        matched: list[dict[str, Any]] = []
        for prof in profiles:
            if not isinstance(prof, dict):
                continue
            bound = extract_companion_agent_from_profile(prof)
            if bound == normalized:
                matched.append(prof)
        return matched
    except Exception:  # noqa: BLE001
        return []
    finally:
        if owns_client:
            await active_client.aclose()


async def fetch_conversation_profile(
    profile_name: str,
    token: str | None = None,
    *,
    client: httpx.AsyncClient | None = None,
) -> dict[str, Any] | None:
    """Fetch a single Dialogflow v2beta1 ConversationProfile resource on its regional endpoint."""
    normalized = normalize_conversation_profile(profile_name)
    parsed = parse_conversation_profile_name(normalized)
    if parsed is None:
        return None
    if not token and client is None:
        return None

    host = dialogflow_host(parsed["location"])
    url = f"https://{host}/v2beta1/{normalized}"
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    owns_client = client is None
    active_client = client or httpx.AsyncClient(timeout=10.0)
    try:
        resp = await active_client.get(url, headers=headers)
        if resp.status_code != 200:
            return None
        data = resp.json()
        return data if isinstance(data, dict) else None
    except Exception:  # noqa: BLE001
        return None
    finally:
        if owns_client:
            await active_client.aclose()


async def fetch_companion_agent(
    agent_name: str,
    token: str | None = None,
    *,
    client: httpx.AsyncClient | None = None,
) -> dict[str, Any] | None:
    """Fetch a Dialogflow v2beta1 `companionAgents/{id}` resource (or legacy CES `apps/{id}` resource)."""
    normalized = normalize_companion_agent(agent_name)
    parsed = parse_companion_agent_name(normalized)
    if parsed is None:
        return None
    if "/apps/" in normalized and "/companionAgents/" not in normalized:
        return await fetch_ces_app(normalized, token=token, client=client)
    if not token and client is None:
        return None

    host = dialogflow_host(parsed["location"])
    url = f"https://{host}/v2beta1/{normalized}"
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    owns_client = client is None
    active_client = client or httpx.AsyncClient(timeout=10.0)
    try:
        resp = await active_client.get(url, headers=headers)
        if resp.status_code != 200:
            return None
        data = resp.json()
        return data if isinstance(data, dict) else None
    except Exception:  # noqa: BLE001
        return None
    finally:
        if owns_client:
            await active_client.aclose()


async def fetch_ces_app(
    agent_name: str,
    token: str | None = None,
    *,
    client: httpx.AsyncClient | None = None,
) -> dict[str, Any] | None:
    """Fetch a CES v1beta App resource."""
    normalized = normalize_companion_agent(agent_name)
    if parse_companion_agent_name(normalized) is None:
        return None
    if not token and client is None:
        return None

    url = f"{CES_BASE}/v1beta/{normalized}"
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    owns_client = client is None
    active_client = client or httpx.AsyncClient(timeout=10.0)
    try:
        resp = await active_client.get(url, headers=headers)
        if resp.status_code != 200:
            return None
        data = resp.json()
        return data if isinstance(data, dict) else None
    except Exception:  # noqa: BLE001
        return None
    finally:
        if owns_client:
            await active_client.aclose()
