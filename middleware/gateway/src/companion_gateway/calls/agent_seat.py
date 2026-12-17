"""Agent Desktop single-seat lease and atomic force-takeover ("Use Here Instead").

Persists one seat record per namespace in ``DocumentBackend`` so an Agent
Desktop tab can reserve the seat, reject a competing live tab with ``409
AGENT_SEAT_OCCUPIED``, or atomically transfer ownership and increment ``epoch``
when ``force=True``.
"""

from __future__ import annotations

import re
import time
from collections.abc import Callable
from typing import Any

from fastapi import APIRouter
from fastapi.responses import JSONResponse
from pydantic import AliasChoices, BaseModel, ConfigDict, Field

from companion_gateway.runtime.documents import Document, DocumentBackend, DocumentTransaction

DEFAULT_SEAT_LEASE_SECONDS = 120
_SAFE_TOKEN_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:@-]{0,127}$")


class AgentSeatOccupiedError(RuntimeError):
    """Another active browser tab holds the agent seat lease."""

    code = "AGENT_SEAT_OCCUPIED"
    status_code = 409

    def __init__(
        self,
        message: str = "Another browser tab currently holds the agent seat.",
        *,
        holder_tab_id: str = "",
        holder_operator_id: str = "",
        expires_at: float = 0.0,
        epoch: int = 1,
    ) -> None:
        super().__init__(message)
        self.holder_tab_id = holder_tab_id
        self.holder_operator_id = holder_operator_id
        self.expires_at = expires_at
        self.epoch = epoch


def _clean_token(raw: str, *, field_name: str, default: str = "") -> str:
    value = raw.strip() if raw else default
    if not value or _SAFE_TOKEN_RE.fullmatch(value) is None:
        raise ValueError(f"invalid {field_name}")
    return value


def _as_float(val: object, default: float = 0.0) -> float:
    if isinstance(val, (int, float)) and not isinstance(val, bool):
        return float(val)
    if isinstance(val, str) and val.strip():
        try:
            return float(val)
        except ValueError:
            return default
    return default


def _as_int(val: object, default: int = 0) -> int:
    if isinstance(val, int) and not isinstance(val, bool):
        return val
    if isinstance(val, float):
        return int(val)
    if isinstance(val, str) and val.strip():
        try:
            return int(val)
        except ValueError:
            return default
    return default


class AgentSeatClaimRequest(BaseModel):
    model_config = ConfigDict(extra="ignore", populate_by_name=True)

    tab_id: str = Field(
        default="",
        max_length=128,
        validation_alias=AliasChoices("tab_id", "tabId"),
    )
    controller_id: str = Field(
        default="",
        max_length=128,
        validation_alias=AliasChoices("controller_id", "controllerId"),
    )
    operator_id: str = Field(
        default="operator",
        max_length=128,
        validation_alias=AliasChoices("operator_id", "operatorId"),
    )
    force: bool = False

    def resolved_tab_id(self) -> str:
        chosen = self.tab_id.strip() or self.controller_id.strip()
        return _clean_token(chosen, field_name="tab_id")

    def resolved_operator_id(self) -> str:
        return _clean_token(self.operator_id or "operator", field_name="operator_id", default="operator")


class AgentSeatReleaseRequest(BaseModel):
    model_config = ConfigDict(extra="ignore", populate_by_name=True)

    tab_id: str = Field(
        default="",
        max_length=128,
        validation_alias=AliasChoices("tab_id", "tabId"),
    )
    controller_id: str = Field(
        default="",
        max_length=128,
        validation_alias=AliasChoices("controller_id", "controllerId"),
    )
    operator_id: str = Field(
        default="operator",
        max_length=128,
        validation_alias=AliasChoices("operator_id", "operatorId"),
    )


class AgentSeatStore:
    """Transactional single-seat lease store backed by ``DocumentBackend``."""

    def __init__(
        self,
        backend: DocumentBackend,
        *,
        namespace: str = "demo-console",
        lease_seconds: int = DEFAULT_SEAT_LEASE_SECONDS,
        clock: Callable[[], float] = time.time,
    ) -> None:
        if lease_seconds < 5:
            raise ValueError("lease_seconds must be at least 5")
        self._backend = backend
        self._path = f"namespaces/{namespace}/agentSeat/current"
        self._lease_seconds = lease_seconds
        self._clock = clock

    def status(self, *, now: float | None = None) -> dict[str, Any]:
        ts = self._clock() if now is None else now
        doc = self._backend.get(self._path) or {}
        return self._project(doc, ts)

    def claim(
        self,
        *,
        tab_id: str,
        operator_id: str = "operator",
        force: bool = False,
        now: float | None = None,
    ) -> dict[str, Any]:
        clean_tab = _clean_token(tab_id, field_name="tab_id")
        clean_operator = _clean_token(
            operator_id or "operator",
            field_name="operator_id",
            default="operator",
        )
        ts = self._clock() if now is None else now
        expires_at = ts + float(self._lease_seconds)

        def _tx(tx: DocumentTransaction) -> dict[str, Any]:
            existing = tx.get(self._path) or {}
            current_tab = str(existing.get("tab_id") or "")
            current_operator = str(existing.get("operator_id") or "")
            current_exp = _as_float(existing.get("expires_at"), 0.0)
            current_epoch = _as_int(existing.get("epoch"), 0)
            same_owner = current_tab == clean_tab and current_operator == clean_operator
            active_other = bool(current_tab) and not same_owner and current_exp > ts

            if active_other and not force:
                raise AgentSeatOccupiedError(
                    holder_tab_id=current_tab,
                    holder_operator_id=current_operator,
                    expires_at=current_exp,
                    epoch=max(1, current_epoch),
                )

            if not current_tab or not same_owner or current_exp <= ts or force:
                next_epoch = current_epoch + 1
            else:
                next_epoch = max(1, current_epoch)

            updated: Document = {
                "id": clean_tab,
                "controller_id": clean_tab,
                "tab_id": clean_tab,
                "operator_id": clean_operator,
                "epoch": next_epoch,
                "claimed_at": ts if not same_owner or current_exp <= ts else _as_float(existing.get("claimed_at"), ts),
                "expires_at": expires_at,
            }
            tx.set(self._path, updated)
            return self._project(updated, ts)

        return self._backend.run_transaction(_tx)

    def release(
        self,
        *,
        tab_id: str = "",
        operator_id: str = "operator",
        force: bool = False,
        now: float | None = None,
    ) -> dict[str, Any]:
        ts = self._clock() if now is None else now

        def _tx(tx: DocumentTransaction) -> dict[str, Any]:
            existing = tx.get(self._path)
            if not existing:
                return self._project({}, ts)
            current_tab = str(existing.get("tab_id") or "")
            current_epoch = _as_int(existing.get("epoch"), 0)
            if not force and tab_id and current_tab and current_tab != tab_id:
                return self._project(existing, ts)
            cleared: Document = {
                "id": "",
                "controller_id": "",
                "tab_id": "",
                "operator_id": "",
                "epoch": current_epoch + 1,
                "claimed_at": 0.0,
                "expires_at": 0.0,
            }
            tx.set(self._path, cleared)
            return self._project(cleared, ts)

        return self._backend.run_transaction(_tx)

    @staticmethod
    def _project(doc: Document, now: float) -> dict[str, Any]:
        tab_id = str(doc.get("tab_id") or "")
        operator_id = str(doc.get("operator_id") or "")
        expires_at = _as_float(doc.get("expires_at"), 0.0)
        epoch = _as_int(doc.get("epoch"), 0)
        occupied = bool(tab_id) and expires_at > now
        return {
            "occupied": occupied,
            "tabId": tab_id if occupied else None,
            "controllerId": tab_id if occupied else None,
            "operatorId": operator_id if occupied else None,
            "epoch": epoch,
            "expiresAt": expires_at if occupied else 0.0,
        }


def build_agent_seat_router(store: AgentSeatStore) -> APIRouter:
    router = APIRouter(prefix="/api/v1/agent-seat", tags=["agent-seat"])

    @router.get("")
    async def get_seat_status() -> dict[str, Any]:
        return store.status()

    @router.post("")
    async def claim_seat(body: AgentSeatClaimRequest) -> Any:
        try:
            tab_id = body.resolved_tab_id()
            operator_id = body.resolved_operator_id()
        except ValueError as exc:
            return JSONResponse(
                status_code=422,
                content={"error": {"code": "INVALID_AGENT_SEAT_CLAIM", "message": str(exc)}},
            )
        try:
            return store.claim(tab_id=tab_id, operator_id=operator_id, force=body.force)
        except AgentSeatOccupiedError as exc:
            return JSONResponse(
                status_code=409,
                content={
                    "error": {
                        "code": exc.code,
                        "message": str(exc),
                        "holderTabId": exc.holder_tab_id,
                        "holderOperatorId": exc.holder_operator_id,
                        "expiresAt": exc.expires_at,
                        "epoch": exc.epoch,
                    }
                },
            )

    @router.post("/release")
    async def release_seat(body: AgentSeatReleaseRequest) -> dict[str, Any]:
        chosen = body.tab_id.strip() or body.controller_id.strip()
        return store.release(tab_id=chosen, operator_id=body.operator_id.strip() or "operator")

    return router
