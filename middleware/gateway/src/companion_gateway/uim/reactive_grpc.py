"""Native gRPC client for Dialogflow v2beta1 Participants.StreamingReactiveCompanionSuggestions.

Dialogflow removed support for ``assistQueryParams.isReactiveQuery = true`` on unary
``Participants.AnalyzeContent`` (returning ``400 INVALID_ARGUMENT``). Because the public
``google-cloud-dialogflow`` wheel does not yet expose the generated stub for
``StreamingReactiveCompanionSuggestions``, this module speaks the protobuf wire format
directly over ``grpc.aio`` on ``<location>-dialogflow.googleapis.com:443``.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from typing import Any

import grpc
from google.cloud.dialogflow_v2beta1.types import GeneratorSuggestion
from google.protobuf.json_format import MessageToDict

LOG = logging.getLogger(__name__)

METHOD_PATH = "/google.cloud.dialogflow.v2beta1.Participants/StreamingReactiveCompanionSuggestions"


def grpc_target(location: str) -> str:
    loc = (location or "global").strip().lower()
    return "dialogflow.googleapis.com:443" if loc == "global" else f"{loc}-dialogflow.googleapis.com:443"


def _encode_varint(value: int) -> bytes:
    out = bytearray()
    while value > 0x7F:
        out.append((value & 0x7F) | 0x80)
        value >>= 7
    out.append(value)
    return bytes(out)


def _encode_string_field(field_number: int, text: str) -> bytes:
    raw = text.encode("utf-8")
    return _encode_varint((field_number << 3) | 2) + _encode_varint(len(raw)) + raw


def encode_reactive_request(participant: str, query: str) -> bytes:
    """Serialize ``StreamingReactiveCompanionSuggestionsRequest(participant=1, text_input=2)``."""
    return _encode_string_field(1, participant) + _encode_string_field(2, query)


def parse_proto_fields(buf: bytes) -> dict[int, list[int | bytes]]:
    """Minimal protobuf wire parser supporting varint (0), 64-bit (1), length-delimited (2), and 32-bit (5)."""
    out: dict[int, list[int | bytes]] = {}
    idx, length = 0, len(buf)
    while idx < length:
        tag = 0
        shift = 0
        while idx < length:
            byte = buf[idx]
            idx += 1
            tag |= (byte & 0x7F) << shift
            if not (byte & 0x80):
                break
            shift += 7
        field_num, wire_type = tag >> 3, tag & 0x7
        if field_num == 0:
            break
        if wire_type == 0:
            val = 0
            shift = 0
            while idx < length:
                byte = buf[idx]
                idx += 1
                val |= (byte & 0x7F) << shift
                if not (byte & 0x80):
                    break
                shift += 7
            out.setdefault(field_num, []).append(val)
        elif wire_type == 2:
            size = 0
            shift = 0
            while idx < length:
                byte = buf[idx]
                idx += 1
                size |= (byte & 0x7F) << shift
                if not (byte & 0x80):
                    break
                shift += 7
            out.setdefault(field_num, []).append(buf[idx : idx + size])
            idx += size
        elif wire_type == 1:
            out.setdefault(field_num, []).append(buf[idx : idx + 8])
            idx += 8
        elif wire_type == 5:
            out.setdefault(field_num, []).append(buf[idx : idx + 4])
            idx += 4
        else:
            break
    return out


def _last_str(fields: dict[int, list[int | bytes]], fno: int) -> str:
    vals = fields.get(fno)
    if vals and isinstance(vals[-1], bytes):
        return vals[-1].decode("utf-8", "replace")
    return ""


def _decode_grounding_metadata(raw: bytes) -> dict[str, Any]:
    fields = parse_proto_fields(raw)
    gm: dict[str, Any] = {}
    if 1 in fields:
        gm["webSearchQueries"] = [
            x.decode("utf-8", "replace") for x in fields[1] if isinstance(x, bytes)
        ]
    chunks: list[dict[str, Any]] = []
    for chunk_bytes in fields.get(3, []):
        if not isinstance(chunk_bytes, bytes):
            continue
        cf = parse_proto_fields(chunk_bytes)
        if 1 in cf and isinstance(cf[1][-1], bytes):
            wf = parse_proto_fields(cf[1][-1])
            web_obj = {
                key: val
                for fno, key in ((1, "uri"), (2, "title"), (3, "domain"))
                if (val := _last_str(wf, fno))
            }
            if web_obj:
                chunks.append({"web": web_obj})
        elif 2 in cf and isinstance(cf[2][-1], bytes):
            rf = parse_proto_fields(cf[2][-1])
            rc_obj = {
                key: val
                for fno, key in ((1, "uri"), (2, "title"), (3, "text"))
                if (val := _last_str(rf, fno))
            }
            if rc_obj:
                chunks.append({"retrievedContext": rc_obj})
    if chunks:
        gm["groundingChunks"] = chunks
    return gm


def _decode_tool_call_suggestion(raw: bytes) -> dict[str, Any]:
    fields = parse_proto_fields(raw)
    out: dict[str, Any] = {}
    if 1 in fields and isinstance(fields[1][-1], bytes):
        try:
            tci = GeneratorSuggestion.ToolCallInfo.deserialize(fields[1][-1])
            pb_msg = getattr(tci, "_pb", tci)
            out["toolCallInfo"] = MessageToDict(pb_msg, preserving_proto_field_name=False)
        except Exception:
            LOG.debug("Failed deserializing ToolCallInfo", exc_info=True)
    if (text_update := _last_str(fields, 2)):
        out["textUpdate"] = text_update
    return out


def decode_reactive_response_frame(raw: bytes) -> dict[str, Any]:
    """Decode one ``StreamingReactiveCompanionSuggestionsResponse`` protobuf frame into camelCase JSON."""
    fields = parse_proto_fields(raw)
    res: dict[str, Any] = {}
    if (chunk_str := _last_str(fields, 1)):
        res["responseChunk"] = chunk_str
    if 3 in fields and isinstance(fields[3][-1], bytes):
        sf = parse_proto_fields(fields[3][-1])
        res["status"] = {
            "code": int(sf[1][-1]) if 1 in sf and isinstance(sf[1][-1], int) else 0,
            "message": _last_str(sf, 2),
        }
    if 4 in fields:
        res["isFinal"] = bool(fields[4][-1])
    if (ar := _last_str(fields, 5)):
        res["answerRecord"] = ar
    if (tmid := _last_str(fields, 8)):
        res["textMessageId"] = tmid
    if 6 in fields and isinstance(fields[6][-1], bytes):
        rf = parse_proto_fields(fields[6][-1])
        rm: dict[str, Any] = {}
        if (final_text := _last_str(rf, 1)):
            rm["response"] = final_text
        if 2 in rf and isinstance(rf[2][-1], bytes):
            gm = _decode_grounding_metadata(rf[2][-1])
            if gm:
                rm["groundingMetadata"] = gm
        if 3 in rf:
            tcs = [
                _decode_tool_call_suggestion(tb) for tb in rf[3] if isinstance(tb, bytes)
            ]
            if tcs:
                rm["toolCalls"] = tcs
        res["reactiveModeFinalResponse"] = rm
    if 7 in fields and isinstance(fields[7][-1], bytes):
        ef = parse_proto_fields(fields[7][-1])
        tcs = [
            _decode_tool_call_suggestion(tb) for tb in ef.get(1, []) if isinstance(tb, bytes)
        ]
        if tcs:
            res["intermediateToolCallEvents"] = {"toolCallSuggestions": tcs}
    return res


def harvest_grounding_chunks_from_tool_calls(tool_calls: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Extract normalized ``groundingChunks`` from tool call results (both structured & JSON string ``content``)."""
    chunks: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()

    def _add_chunk(chunk: dict[str, Any]) -> None:
        rc = chunk.get("retrievedContext") or chunk.get("retrieved_context")
        web = chunk.get("web")
        if isinstance(rc, dict):
            uri = str(rc.get("uri") or "")
            title = str(rc.get("title") or "")
            key = (uri, title)
            if key not in seen and (uri or title or rc.get("text")):
                seen.add(key)
                norm_rc: dict[str, Any] = {}
                if uri:
                    norm_rc["uri"] = uri
                if title:
                    norm_rc["title"] = title
                if rc.get("text"):
                    norm_rc["text"] = str(rc["text"])
                chunks.append({"retrievedContext": norm_rc})
        elif isinstance(web, dict):
            uri = str(web.get("uri") or "")
            title = str(web.get("title") or "")
            key = (uri, title)
            if key not in seen and (uri or title):
                seen.add(key)
                chunks.append({"web": dict(web)})

    for tc in tool_calls:
        raw_info = tc.get("toolCallInfo")
        info: dict[str, Any] = raw_info if isinstance(raw_info, dict) else tc
        raw_res = info.get("toolCallResult")
        res: dict[str, Any] = raw_res if isinstance(raw_res, dict) else {}
        gm = res.get("groundingMetadata") or res.get("grounding_metadata")
        if isinstance(gm, dict):
            for c in gm.get("groundingChunks") or gm.get("grounding_chunks") or []:
                if isinstance(c, dict):
                    _add_chunk(c)
        content_str = res.get("content")
        if isinstance(content_str, str) and "grounding" in content_str:
            try:
                parsed = json.loads(content_str)
            except ValueError:
                parsed = None
            if isinstance(parsed, dict):
                c_gm = parsed.get("groundingMetadata") or parsed.get("grounding_metadata")
                if isinstance(c_gm, dict):
                    for c in c_gm.get("groundingChunks") or c_gm.get("grounding_chunks") or []:
                        if isinstance(c, dict):
                            _add_chunk(c)
    return chunks


async def stream_reactive_companion_grpc(
    participant: str,
    query: str,
    *,
    access_token: str,
    user_project: str,
    location: str,
    timeout_seconds: float = 35.0,
) -> AsyncIterator[dict[str, Any]]:
    """Stream ``StreamingReactiveCompanionSuggestions`` frames from Dialogflow over native gRPC."""
    done = asyncio.Event()
    req_bytes = encode_reactive_request(participant, query)

    async def _requests() -> AsyncIterator[bytes]:
        yield req_bytes
        try:
            await asyncio.wait_for(done.wait(), timeout=timeout_seconds)
        except TimeoutError:
            return

    creds = grpc.composite_channel_credentials(
        grpc.ssl_channel_credentials(),
        grpc.access_token_call_credentials(access_token),
    )
    metadata = [("x-goog-user-project", user_project)] if user_project else []
    async with grpc.aio.secure_channel(grpc_target(location), creds) as channel:
        rpc = channel.stream_stream(
            METHOD_PATH,
            request_serializer=lambda b: b,
            response_deserializer=lambda b: b,
        )
        call = rpc(_requests(), metadata=metadata, timeout=timeout_seconds)
        try:
            async for raw_frame in call:
                frame = decode_reactive_response_frame(raw_frame)
                yield frame
                status_code = int((frame.get("status") or {}).get("code") or 0)
                if status_code != 0:
                    done.set()
                    break
                if frame.get("isFinal") and "reactiveModeFinalResponse" in frame:
                    done.set()
                    break
        finally:
            done.set()


ReactiveStreamFn = Callable[[str, str, str, str, str], AsyncIterator[dict[str, Any]]]


class ReactiveStreamStatusError(RuntimeError):
    """Raised when ``StreamingReactiveCompanionSuggestions`` returns a non-zero RPC status frame."""

    def __init__(self, code: int, message: str) -> None:
        super().__init__(f"reactive stream status {code}")
        self.code = code
        self.rpc_message = message


async def collect_reactive_suggestion_envelope(
    participant: str,
    conversation: str,
    query: str,
    *,
    access_token: str,
    user_project: str,
    location: str,
    timeout_seconds: float = 35.0,
    message_id: str | None = None,
    stream_fn: ReactiveStreamFn | None = None,
    on_frame: Callable[[dict[str, Any]], Awaitable[None]] | None = None,
) -> dict[str, Any]:
    """Run a reactive Companion query and assemble the ``humanAgentSuggestionResults`` envelope."""
    chunks_text: list[str] = []
    tool_calls: list[dict[str, Any]] = []
    final_resp: dict[str, Any] = {}
    answer_record = ""
    text_message_id = ""
    rpc_error: tuple[int, str] | None = None

    iterator = (
        stream_fn(participant, query, access_token, user_project, location)
        if stream_fn is not None
        else stream_reactive_companion_grpc(
            participant,
            query,
            access_token=access_token,
            user_project=user_project,
            location=location,
            timeout_seconds=timeout_seconds,
        )
    )

    async for frame in iterator:
        if on_frame is not None:
            await on_frame(frame)
        status_obj = frame.get("status")
        if isinstance(status_obj, dict) and int(status_obj.get("code") or 0) != 0:
            rpc_error = (int(status_obj["code"]), str(status_obj.get("message") or ""))
            break
        rc = frame.get("responseChunk")
        if isinstance(rc, str) and rc:
            chunks_text.append(rc)
        ar = frame.get("answerRecord")
        if isinstance(ar, str) and ar:
            answer_record = ar
        tmid = frame.get("textMessageId")
        if isinstance(tmid, str) and tmid:
            text_message_id = tmid
        inter = frame.get("intermediateToolCallEvents")
        if isinstance(inter, dict):
            for tc in inter.get("toolCallSuggestions") or []:
                if isinstance(tc, dict):
                    tool_calls.append(tc)
        rm = frame.get("reactiveModeFinalResponse")
        if isinstance(rm, dict):
            final_resp = rm
            for tc in rm.get("toolCalls") or []:
                if isinstance(tc, dict):
                    tool_calls.append(tc)

    if rpc_error is not None and not final_resp and not chunks_text:
        raise ReactiveStreamStatusError(rpc_error[0], rpc_error[1])

    answer_text = str(final_resp.get("response") or "").strip() or "".join(chunks_text).strip()
    gm: dict[str, Any] = {}
    raw_gm = final_resp.get("groundingMetadata")
    if isinstance(raw_gm, dict):
        gm = dict(raw_gm)
    if not gm.get("groundingChunks") and tool_calls:
        harvested = harvest_grounding_chunks_from_tool_calls(tool_calls)
        if harvested:
            gm["groundingChunks"] = harvested

    now_ms = int(time.time() * 1000)
    resolved_msg_id = message_id or text_message_id or f"reactive-{now_ms}"
    if not answer_record:
        parent = (
            conversation.rsplit("/conversations/", 1)[0]
            if "/conversations/" in conversation
            else f"projects/{user_project}/locations/{location}"
        )
        answer_record = f"{parent}/answerRecords/{resolved_msg_id}"

    reactive_obj: dict[str, Any] = {
        "query": query,
        "response": answer_text,
        "answer": answer_text,
    }
    if gm:
        reactive_obj["groundingMetadata"] = gm
    if tool_calls:
        reactive_obj["toolCalls"] = tool_calls

    return {
        "message": {
            "name": f"{conversation}/messages/{resolved_msg_id}",
            "content": query,
            "languageCode": "en-US",
            "participantRole": "HUMAN_AGENT",
        },
        "humanAgentSuggestionResults": [
            {
                "generateCompanionSuggestionsResponse": {
                    "answerRecord": answer_record,
                    "companionSuggestion": {
                        "reactiveResponse": reactive_obj,
                        "guidances": [],
                    },
                }
            }
        ],
    }
