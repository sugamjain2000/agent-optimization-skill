"""Twilio signatures over configured public URLs and all received form values.

Ported from the voice pilot's ``backend/telephony/validation.py``. There is no
validation bypass and request Host or forwarded headers are never trusted.
Raw percent encoding and query ordering remain part of the signature; the
caller supplies ASGI scope bytes. See
https://www.twilio.com/docs/usage/security#validating-requests.
"""

from __future__ import annotations

import hmac
from collections.abc import Iterable, Mapping
from typing import Any
from urllib.parse import urlsplit

from starlette.datastructures import FormData
from twilio.request_validator import RequestValidator


def canonical_url(
    public_origin: str,
    raw_path: bytes,
    query_string: bytes = b"",
    *,
    websocket: bool = False,
) -> str:
    """Build the exact configured URL; no normalization or proxy fallback.

    Configure an HTTPS origin (HTTP is permitted only on loopback). Stream
    handshakes use that same origin with wss/ws.
    """

    parsed = urlsplit(public_origin)
    if (
        parsed.scheme not in {"https", "http"}
        or not parsed.hostname
        or parsed.username is not None
        or parsed.password is not None
        or parsed.path
        or parsed.query
        or parsed.fragment
        or public_origin != f"{parsed.scheme}://{parsed.netloc}"
    ):
        raise ValueError("Twilio public origin must be an exact HTTP(S) origin")
    if parsed.scheme == "http" and parsed.hostname not in {"localhost", "127.0.0.1", "::1"}:
        raise ValueError("Twilio requires HTTPS outside loopback")
    # urlsplit defers invalid-port validation until this property is accessed.
    _ = parsed.port
    path = raw_path.decode("ascii")
    query = query_string.decode("ascii")
    if (
        not path.startswith("/")
        or path.startswith("//")
        or "?" in path
        or "#" in path
        or "#" in query
        or any(ord(char) <= 32 or ord(char) == 127 for char in path + query)
    ):
        raise ValueError("Invalid raw callback path or query")
    scheme = {"http": "ws", "https": "wss"}[parsed.scheme] if websocket else parsed.scheme
    return f"{scheme}://{parsed.netloc}{path}{'?' + query if query else ''}"


def signature_ok(
    url: str,
    form: Mapping[str, str] | Iterable[tuple[str, str]],
    signature: str,
    auth_token: str,
) -> bool:
    """Validate form/handshake only; JSON body-hash webhooks are not supported.

    RequestValidator.compute_signature retains Twilio's sorting/duplicate-value
    semantics. Its broader validate() method tries alternate URL ports; use a
    constant-time comparison here to enforce this application's exact URL.
    Pass FormData directly, or its multi_items(), never dict(await form()).
    """

    if not auth_token or not signature or not signature.isascii():
        return False
    params: Any
    if isinstance(form, FormData):
        params = form
    elif isinstance(form, Mapping):
        # Preserve any Mapping implementing multidict access (QueryDict etc.).
        if hasattr(form, "getlist") or hasattr(form, "getall"):
            params = form
        else:
            params = FormData(list(form.items()))
    else:
        params = FormData(list(form))
    try:
        expected = RequestValidator(auth_token).compute_signature(url, params)
        return hmac.compare_digest(expected, signature)
    except (TypeError, ValueError):
        # Uploaded files/non-string values are not Twilio form parameters.
        return False


__all__ = ["canonical_url", "signature_ok"]
