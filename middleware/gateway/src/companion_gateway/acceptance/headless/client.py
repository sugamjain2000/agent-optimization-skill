"""Bounded stdlib HTTP client with one isolated browser cookie jar per seat."""

from __future__ import annotations

import http.cookiejar
import json
import secrets
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any

_TRANSIENT_STATUSES = frozenset({429, 500, 502, 503, 504})


class RunnerRequestError(RuntimeError):
    """Safe runner failure that never carries response bodies or credentials."""


@dataclass(frozen=True, slots=True)
class ApiResponse:
    status: int
    body: dict[str, Any]


class SeatClient:
    """One scripted browser seat with its own cookies and controller lease."""

    def __init__(self, role: str, origin: str, *, retries: int = 3) -> None:
        self.role = role
        self.origin = origin.rstrip("/")
        self.controller_id = f"headless-{role}-{secrets.token_hex(8)}"
        self.controller_epoch = 1
        self._retries = retries
        self._opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar())
        )

    def request(
        self,
        method: str,
        path: str,
        body: dict[str, Any] | None = None,
        *,
        controller: bool = True,
        headers: dict[str, str] | None = None,
        timeout: float = 30.0,
    ) -> ApiResponse:
        request_headers = {"Accept": "application/json"}
        if body is not None:
            request_headers["Content-Type"] = "application/json"
        if controller:
            request_headers["X-Pilot-Controller-ID"] = self.controller_id
            request_headers["X-Pilot-Controller-Epoch"] = str(self.controller_epoch)
        if method != "GET":
            request_headers["Idempotency-Key"] = secrets.token_hex(12)
        request_headers.update(headers or {})
        encoded = json.dumps(body, separators=(",", ":")).encode() if body is not None else None

        response = ApiResponse(status=0, body={})
        for attempt in range(self._retries + 1):
            request = urllib.request.Request(
                f"{self.origin}{path}",
                data=encoded,
                method=method,
                headers=request_headers,
            )
            retry_after: str | None = None
            try:
                with self._opener.open(request, timeout=timeout) as opened:
                    raw = opened.read()
                    parsed = json.loads(raw) if raw else {}
                    response = ApiResponse(
                        status=opened.status,
                        body=parsed if isinstance(parsed, dict) else {},
                    )
                    retry_after = opened.headers.get("Retry-After")
            except urllib.error.HTTPError as error:
                raw = error.read()
                try:
                    parsed = json.loads(raw) if raw else {}
                except (UnicodeDecodeError, json.JSONDecodeError):
                    parsed = {}
                response = ApiResponse(
                    status=error.code,
                    body=parsed if isinstance(parsed, dict) else {},
                )
                retry_after = error.headers.get("Retry-After")
            except (TimeoutError, OSError, urllib.error.URLError):
                response = ApiResponse(status=0, body={})

            if response.status not in _TRANSIENT_STATUSES and response.status != 0:
                return response
            if attempt == self._retries:
                return response
            try:
                delay = float(retry_after) if retry_after is not None else 0.5 * (2**attempt)
            except ValueError:
                delay = 0.5 * (2**attempt)
            time.sleep(min(max(delay, 0.0), 5.0))
        return response

    def require(
        self,
        method: str,
        path: str,
        body: dict[str, Any] | None = None,
        *,
        statuses: frozenset[int] = frozenset({200}),
        controller: bool = True,
        headers: dict[str, str] | None = None,
        label: str,
    ) -> dict[str, Any]:
        response = self.request(
            method,
            path,
            body,
            controller=controller,
            headers=headers,
        )
        if response.status not in statuses:
            error = response.body.get("error")
            code = error.get("code") if isinstance(error, dict) else "NO_RESPONSE"
            raise RunnerRequestError(f"{label} failed ({response.status or 'transport'}, {code})")
        return response.body

    def claim_control(self) -> None:
        body = self.require(
            "PUT",
            "/api/v1/session/controller",
            {"controllerId": self.controller_id, "takeOver": True},
            controller=False,
            label=f"{self.role} controller claim",
        )
        self.controller_epoch = int(body.get("epoch", self.controller_epoch))


__all__ = ["ApiResponse", "RunnerRequestError", "SeatClient"]
