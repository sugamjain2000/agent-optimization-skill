"""Async gRPC-WebChannel client for Dialogflow v2beta1 StreamingReactiveCompanionSuggestions."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import random
import re
import urllib.parse
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping, Sequence
from typing import Any

import httpx

from companion_gateway.provider.auth import AdcTokenSource

LOG = logging.getLogger(__name__)

CHANNEL_PATH = (
    "google.cloud.dialogflow.v2beta1.Participants/"
    "StreamingReactiveCompanionSuggestions/channel"
)
STREAMING_METHODS: dict[str, str] = {
    "streaming_reactive_companion_suggestions": CHANNEL_PATH,
    "StreamingReactiveCompanionSuggestions": CHANNEL_PATH,
}

_LOCATION_RE = re.compile(r"/locations/([^/]+)/")
_PROJECT_RE = re.compile(r"^projects/([^/]+)/")
WEBCHANNEL_SID_REGEX = re.compile(r'\[\s*"c"\s*,\s*"([^"]+)"')
_HTTP_STATUS_TO_GRPC = {400: 3, 401: 16, 403: 7, 404: 5, 429: 8, 503: 14}
_RETRYABLE_CODES = {5, 7, 16}
_RETRYABLE_TEXT = (
    "not found",
    "not_found",
    "permission",
    "unauthenticated",
    "authentication credentials",
    "http 401",
    "http 403",
    "http 404",
    "webchannel init",
    "no webchannel sid",
)

_SHARED_TOKEN_SOURCE: AdcTokenSource | None = None
_CONVERSATION_HOST: dict[str, str] = {}


def webchannel_host_candidates(location: str) -> list[str]:
    """Return ordered WebChannel hosts to try for a participant in ``location``."""

    override = os.environ.get("UIM_WEBCHANNEL_HOST", "").strip()
    if override:
        return [override.replace("https://", "").rstrip("/")]
    loc = (location or "global").strip().lower()
    prod_host = f"{loc}-dialogflow-webchannel.googleapis.com"
    staging_host = (
        "staging-qual-dialogflow-webchannel.sandbox.googleapis.com"
        if loc == "global"
        else f"staging-qual-{loc}-dialogflow-webchannel.sandbox.googleapis.com"
    )
    hosts = [prod_host, staging_host]
    return hosts[::-1] if os.environ.get("UIM_ENV", "prod").strip().lower() == "staging" else hosts


def conversation_of(participant: str) -> str:
    return (participant or "").split("/participants/")[0]


def location_from_participant(participant: str) -> str:
    match = _LOCATION_RE.search(participant or "")
    return match.group(1) if match else "global"


def project_from_participant(participant: str) -> str:
    match = _PROJECT_RE.match(participant or "")
    return match.group(1) if match else ""


def _snake_to_camel_key(key: str) -> str:
    parts = key.split("_")
    return parts[0] + "".join(x.title() for x in parts[1:])


def snake_to_camel(obj: Any) -> Any:
    if isinstance(obj, dict):
        return {_snake_to_camel_key(str(k)): snake_to_camel(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [snake_to_camel(v) for v in obj]
    return obj


def _format_webchannel_message(reqs: Sequence[Mapping[str, Any]], ofs: int = 0) -> str:
    params = [
        f"req{i}___data__={urllib.parse.quote(json.dumps(dict(r)))}"
        for i, r in enumerate(reqs)
    ]
    return f"count={len(reqs)}&ofs={ofs}&" + "&".join(params)


def _extract_webchannel_chunks(buffer: str, *, flush: bool = False) -> tuple[list[str], str]:
    """Parse WebChannel length-prefixed chunks ('<len>\\n<json>') or raw JSON array frames."""

    chunks: list[str] = []
    while True:
        nl = buffer.find("\n")
        if nl == -1:
            break
        prefix = buffer[:nl].strip()
        if prefix.isdigit():
            size = int(prefix)
            if len(buffer) < nl + 1 + size:
                break
            chunks.append(buffer[nl + 1 : nl + 1 + size])
            buffer = buffer[nl + 1 + size :]
        elif prefix.startswith("["):
            chunks.append(prefix)
            buffer = buffer[nl + 1 :]
        else:
            buffer = buffer[nl + 1 :]
    if flush and buffer.strip().startswith("["):
        chunks.append(buffer.strip())
        buffer = ""
    return chunks, buffer


def _error_message(err: Any) -> str:
    return str(err.get("message") or json.dumps(err)) if isinstance(err, dict) else str(err)


def _error_code(err: Any, default: int = 13) -> int:
    return int(err["code"]) if isinstance(err, dict) and isinstance(err.get("code"), int) else default


def _decode_webchannel_payload(chunk_text: str) -> list[dict[str, Any]]:
    """Decode one WebChannel JSON frame into {'type': 'data'|'error'|'close', ...} events."""

    try:
        frames = json.loads(chunk_text)
    except Exception as exc:
        return [{"type": "error", "code": 13, "payload": f"Error parsing WebChannel response: {exc}"}]
    events: list[dict[str, Any]] = []
    if not isinstance(frames, list):
        return events
    for frame in frames:
        try:
            body = frame[1]
            payload = body[0] if isinstance(body, list) and body else body
        except (IndexError, TypeError, KeyError):
            continue
        if isinstance(payload, dict) and "__data__" in payload:
            unwrapped = payload["__data__"]
            if isinstance(unwrapped, str):
                try:
                    unwrapped = json.loads(unwrapped)
                except ValueError:
                    pass
            payload = unwrapped
        if isinstance(payload, str):
            if payload in ("stop", "close"):
                events.append({"type": "close", "payload": payload})
            continue
        if (
            isinstance(payload, list)
            and payload
            and isinstance(payload[0], dict)
            and "error" in payload[0]
        ):
            err_obj = payload[0]["error"]
            events.append(
                {"type": "error", "code": _error_code(err_obj), "payload": _error_message(err_obj)}
            )
            continue
        if not isinstance(payload, dict):
            continue
        if "error" in payload:
            err_obj = payload["error"]
            events.append(
                {"type": "error", "code": _error_code(err_obj), "payload": _error_message(err_obj)}
            )
            continue
        if "__sm__" in payload or "__headers__" in payload:
            meta = payload.get("__sm__") or {}
            status = meta.get("status") if isinstance(meta, dict) else None
            st = status[0] if isinstance(status, list) and status else status
            code = st.get("code", 0) if isinstance(st, dict) else 0
            if code:
                events.append({"type": "error", "code": int(code), "payload": _error_message(st)})
            else:
                events.append({"type": "close", "payload": "status_ok"})
            continue
        events.append({"type": "data", "payload": snake_to_camel(payload)})
    return events


def _is_wrong_backend_error(message: str, code: int) -> bool:
    return code in _RETRYABLE_CODES or any(t in (message or "").lower() for t in _RETRYABLE_TEXT)


async def _default_auth_headers(project: str) -> dict[str, str]:
    global _SHARED_TOKEN_SOURCE
    try:
        if _SHARED_TOKEN_SOURCE is None:
            _SHARED_TOKEN_SOURCE = AdcTokenSource()
        bearer = await _SHARED_TOKEN_SOURCE.token()
        headers = {"Authorization": f"Bearer {bearer}"}
        if project:
            headers["x-goog-user-project"] = project
        return headers
    except Exception:
        headers = {"Authorization": "Bearer local-bearer-token"}
        if project:
            headers["x-goog-user-project"] = project
        return headers


def _default_client() -> httpx.AsyncClient:
    return httpx.AsyncClient(
        timeout=httpx.Timeout(connect=10.0, read=65.0, write=10.0, pool=10.0)
    )


class WebChannelStream:
    """Async 3-step gRPC-WebChannel stream for UIM StreamingReactiveCompanionSuggestions."""

    def __init__(
        self,
        stream_id: str,
        payload: dict[str, Any],
        emit: Callable[[str, dict[str, Any]], Awaitable[None]],
        *,
        channel_path: str = CHANNEL_PATH,
        on_finished: Callable[[WebChannelStream], None] | None = None,
        client_factory: Callable[[], httpx.AsyncClient] | None = None,
        token_provider: Callable[[str], dict[str, str] | Awaitable[dict[str, str]]] | None = None,
    ) -> None:
        self.stream_id = stream_id
        self.payload = dict(payload)
        self.emit = emit
        self.channel_path = channel_path
        self.on_finished = on_finished
        self._client_factory = client_factory or _default_client
        self._token_provider = token_provider
        participant = str(self.payload.get("participant") or "")
        self.conversation = conversation_of(participant)
        self.user_project = (
            os.environ.get("UIM_USER_PROJECT", "").strip()
            or project_from_participant(participant)
        )
        hosts = webchannel_host_candidates(location_from_participant(participant))
        cached = _CONVERSATION_HOST.get(self.conversation)
        if cached in hosts:
            hosts.remove(cached)
            hosts.insert(0, cached)
        self.hosts = hosts
        self.chunks = 0
        self.error: str | None = None
        self.endpoint_url = ""
        self.sid = ""
        self.gsid = ""
        self.rid = random.randint(10000, 89999)
        self.ofs = 0
        self._closed = False
        self._task: asyncio.Task[None] | None = None
        self._reader_task: asyncio.Task[None] | None = None
        self._base_headers: dict[str, str] = {}

    def _headers(self, *, post: bool = False) -> dict[str, str]:
        headers = dict(self._base_headers)
        headers["X-Goog-Api-Client"] = "gl-python"
        if self.user_project and "x-goog-user-project" not in {k.lower() for k in headers}:
            headers["x-goog-user-project"] = self.user_project
        if post:
            headers["X-WebChannel-Content-Type"] = "application/json"
            headers["Content-Type"] = "application/x-www-form-urlencoded"
        return headers

    def start(self) -> asyncio.Task[None]:
        self._task = asyncio.create_task(self._run())
        return self._task

    async def wait(self) -> None:
        if self._task is not None:
            await asyncio.gather(self._task, return_exceptions=True)

    async def cancel(self, cancel_payload: Mapping[str, Any] | None = None) -> None:
        """Forward cancelReactiveQuery with ofs=1 (when open) and close the stream cleanly."""

        self._closed = True
        msg = dict(cancel_payload or {"cancelReactiveQuery": True})
        if self.endpoint_url and self.sid and self.gsid:
            try:
                async with self._client_factory() as client:
                    post_url = (
                        f"{self.endpoint_url}?VER=8&RID={self.rid}"
                        f"&SID={self.sid}&gsessionid={self.gsid}&AID=0"
                    )
                    body = _format_webchannel_message([msg], ofs=max(self.ofs, 1))
                    await client.post(
                        post_url, content=body.encode("utf-8"), headers=self._headers(post=True)
                    )
                    self.rid += 1
                    self.ofs += 1
            except Exception:
                LOG.debug("WebChannel cancel forward failed for %s", self.stream_id, exc_info=True)
        await self.close("cancel")

    async def close(self, _reason: str = "closed") -> None:
        self._closed = True
        for task in (self._reader_task, self._task):
            if task is not None and not task.done() and task is not asyncio.current_task():
                task.cancel()
        if self.on_finished is not None:
            self.on_finished(self)

    async def _resolve_headers(self) -> dict[str, str]:
        if self._token_provider is not None:
            provided = self._token_provider(self.user_project)
            if asyncio.iscoroutine(provided) or isinstance(provided, Awaitable):
                return dict(await provided)
            return dict(provided)
        return await _default_auth_headers(self.user_project)

    async def _run(self) -> None:
        try:
            self._base_headers = await self._resolve_headers()
            for idx, host in enumerate(self.hosts):
                if self._closed:
                    return
                retryable, err_code, err_msg = await self._attempt_host(
                    host, has_fallback=idx + 1 < len(self.hosts)
                )
                if self._closed or self.chunks > 0:
                    break
                if retryable and idx + 1 < len(self.hosts):
                    continue
                if err_msg is not None:
                    self.error = f"{err_code}: {err_msg}"
                    await self.emit(
                        "stream-error",
                        {
                            "streamId": self.stream_id,
                            "payload": {
                                "error": {
                                    "code": err_code,
                                    "status": "INTERNAL",
                                    "message": err_msg,
                                }
                            },
                        },
                    )
                    return

            if not self._closed and self.chunks == 0 and self.error is None:
                msg = "Stream closed by server without returning any data chunks"
                self.error = f"2: {msg}"
                await self.emit(
                    "stream-error",
                    {
                        "streamId": self.stream_id,
                        "payload": {"error": {"code": 2, "status": "UNKNOWN", "message": msg}},
                    },
                )
        finally:
            if self.on_finished is not None:
                self.on_finished(self)

    async def _dispatch_decoded_chunks(
        self, raw_chunks: Sequence[str], host: str, stream_error: list[tuple[int, str]]
    ) -> bool:
        for text in raw_chunks:
            for ev in _decode_webchannel_payload(text):
                if ev["type"] == "error":
                    stream_error.append((int(ev.get("code", 13)), str(ev["payload"])))
                    return True
                if ev["type"] == "close":
                    return True
                self.chunks += 1
                _CONVERSATION_HOST[self.conversation] = host
                await self.emit(
                    "stream-data", {"streamId": self.stream_id, "payload": ev["payload"]}
                )
        return False

    async def _attempt_host(self, host: str, *, has_fallback: bool) -> tuple[bool, int, str | None]:
        self.endpoint_url = f"https://{host}/{self.channel_path}"
        init_rid = self.rid
        self.rid += 1
        backchannel_started = asyncio.Event()
        post_completed = asyncio.Event()
        stream_error: list[tuple[int, str]] = []

        async with self._client_factory() as client:
            init_url = (
                f"{self.endpoint_url}?VER=8&MODE=init&RID={init_rid}&X-HTTP-Session-Id=gsessionid"
            )
            try:
                init_resp = await client.post(
                    init_url, content=b"count=0", headers=self._headers(post=True)
                )
            except Exception as exc:
                return has_fallback, 13, f"WebChannel init failure: {exc}"

            if init_resp.status_code != 200:
                code = _HTTP_STATUS_TO_GRPC.get(init_resp.status_code, 13)
                msg = f"WebChannel init HTTP {init_resp.status_code}"
                return has_fallback and _is_wrong_backend_error(msg, code), code, msg

            match = WEBCHANNEL_SID_REGEX.search(init_resp.text)
            if not match:
                return has_fallback, 13, "No WebChannel SID in init response"
            self.sid = match.group(1)
            lower_headers = {k.lower(): v for k, v in init_resp.headers.items()}
            self.gsid = (
                lower_headers.get("x-http-session-id")
                or lower_headers.get("x-webchannel-session")
                or self.sid
            )

            get_url = (
                f"{self.endpoint_url}?VER=8&RID=rpc&SID={self.sid}"
                f"&gsessionid={self.gsid}&AID=0&CI=0&TYPE=xmlhttp"
            )

            async def _read_backchannel() -> None:
                buf = ""
                try:
                    backchannel_started.set()
                    async with client.stream(
                        "GET", get_url, headers=self._headers(post=False)
                    ) as resp:
                        await post_completed.wait()
                        if resp.status_code != 200:
                            code = _HTTP_STATUS_TO_GRPC.get(resp.status_code, 13)
                            stream_error.append(
                                (code, f"WebChannel backchannel HTTP {resp.status_code}")
                            )
                            return
                        async for piece in resp.aiter_text():
                            if self._closed:
                                return
                            buf += piece
                            raw_chunks, buf = _extract_webchannel_chunks(buf)
                            if await self._dispatch_decoded_chunks(raw_chunks, host, stream_error):
                                return
                        if buf.strip() and not self._closed:
                            raw_chunks, _ = _extract_webchannel_chunks(buf, flush=True)
                            await self._dispatch_decoded_chunks(raw_chunks, host, stream_error)
                except asyncio.CancelledError:
                    return
                except Exception as exc:
                    if not self._closed:
                        stream_error.append((13, f"WebChannel backchannel failure: {exc}"))
                finally:
                    backchannel_started.set()

            self._reader_task = asyncio.create_task(_read_backchannel())
            await backchannel_started.wait()
            await asyncio.sleep(0)

            post_url = (
                f"{self.endpoint_url}?VER=8&RID={self.rid}"
                f"&SID={self.sid}&gsessionid={self.gsid}&AID=0"
            )
            self.rid += 1
            body_str = _format_webchannel_message([self.payload], ofs=self.ofs)
            self.ofs += 1
            try:
                post_resp = await client.post(
                    post_url, content=body_str.encode("utf-8"), headers=self._headers(post=True)
                )
            except Exception as exc:
                post_completed.set()
                await asyncio.gather(self._reader_task, return_exceptions=True)
                return has_fallback, 13, f"WebChannel post failure: {exc}"

            post_completed.set()
            if post_resp.status_code != 200:
                await asyncio.gather(self._reader_task, return_exceptions=True)
                code = _HTTP_STATUS_TO_GRPC.get(post_resp.status_code, 13)
                msg = f"WebChannel post HTTP {post_resp.status_code}"
                return has_fallback and _is_wrong_backend_error(msg, code), code, msg

            await asyncio.gather(self._reader_task, return_exceptions=True)

        if stream_error:
            err_code, err_msg = stream_error[0]
            return (
                has_fallback and self.chunks == 0 and _is_wrong_backend_error(err_msg, err_code),
                err_code,
                err_msg,
            )
        return False, 0, None


async def stream_reactive_companion_suggestions(
    participant: str,
    text_input: str,
    *,
    client_factory: Callable[[], httpx.AsyncClient] | None = None,
    token_provider: Callable[[str], dict[str, str] | Awaitable[dict[str, str]]] | None = None,
) -> AsyncIterator[dict[str, Any]]:
    """Async generator yielding camelCased StreamingReactiveCompanionSuggestions chunks."""

    queue: asyncio.Queue[dict[str, Any] | None] = asyncio.Queue()

    async def _on_emit(event: str, data: dict[str, Any]) -> None:
        await queue.put(data["payload"] if event == "stream-data" else None)

    stream = WebChannelStream(
        "gen",
        {"participant": participant, "textInput": text_input},
        _on_emit,
        on_finished=lambda _s: queue.put_nowait(None),
        client_factory=client_factory,
        token_provider=token_provider,
    )
    stream.start()
    while True:
        item = await queue.get()
        if item is None:
            break
        yield item


__all__ = [
    "CHANNEL_PATH",
    "STREAMING_METHODS",
    "WEBCHANNEL_SID_REGEX",
    "WebChannelStream",
    "_decode_webchannel_payload",
    "_extract_webchannel_chunks",
    "_format_webchannel_message",
    "conversation_of",
    "location_from_participant",
    "project_from_participant",
    "snake_to_camel",
    "stream_reactive_companion_suggestions",
    "webchannel_host_candidates",
]
