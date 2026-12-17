"""Environment-only Twilio credentials and callback origin.

Ported from the voice pilot's ``backend/telephony/config.py``. Secrets never
live in ``console.config.toml`` or Git; the checked-in file only carries the
``[telephony] enabled`` switch. Values arrive through ``CONSOLE_TWILIO_*``
environment variables (or explicit injection in tests).
"""

from __future__ import annotations

import os
import re

from pydantic import BaseModel, ConfigDict, Field, field_validator

_ACCOUNT_SID = re.compile(r"^AC[0-9a-fA-F]{32}$")
_API_KEY_SID = re.compile(r"^SK[0-9a-fA-F]{32}$")
_E164 = re.compile(r"^\+[1-9][0-9]{7,14}$")


class TwilioSettings(BaseModel):
    """Server-only Twilio identity; secrets are excluded from reprs."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    account_sid: str = Field(pattern=_ACCOUNT_SID)
    auth_token: str = Field(min_length=1, max_length=128, repr=False)
    api_key_sid: str = Field(pattern=_API_KEY_SID)
    api_key_secret: str = Field(min_length=1, max_length=128, repr=False)
    # The dedicated inbound number; empty until a deployment selects one.
    number: str = ""
    # Exact configured public origin used to canonicalize signed Twilio
    # callbacks. Never the request Host or a forwarded header.
    public_origin: str = Field(min_length=8, max_length=256)
    token_ttl_seconds: int = Field(default=300, ge=60, le=3600)

    @field_validator("number")
    @classmethod
    def _number(cls, value: str) -> str:
        if value and _E164.fullmatch(value) is None:
            raise ValueError("Twilio number must use E.164 format")
        return value

    @field_validator("public_origin")
    @classmethod
    def _origin(cls, value: str) -> str:
        # canonical_url enforces the exact-origin and loopback-only-HTTP rules.
        from companion_gateway.telephony.validation import canonical_url

        canonical_url(value, b"/")
        return value

    @classmethod
    def from_environment(cls) -> TwilioSettings | None:
        """Return settings only when the deployment opted in via env."""

        if not os.environ.get("CONSOLE_TWILIO_ACCOUNT_SID"):
            return None
        return cls(
            account_sid=os.environ.get("CONSOLE_TWILIO_ACCOUNT_SID", ""),
            auth_token=os.environ.get("CONSOLE_TWILIO_AUTH_TOKEN", ""),
            api_key_sid=os.environ.get("CONSOLE_TWILIO_API_KEY_SID", ""),
            api_key_secret=os.environ.get("CONSOLE_TWILIO_API_KEY_SECRET", ""),
            number=os.environ.get("CONSOLE_TWILIO_NUMBER", ""),
            public_origin=os.environ.get("CONSOLE_TWILIO_PUBLIC_ORIGIN", ""),
        )


__all__ = ["TwilioSettings"]
