"""Server-only Twilio API adapter; browser grants never permit outgoing calls.

Ported from the voice pilot's ``backend/telephony/client.py``.
"""

from __future__ import annotations

import asyncio
from typing import Any

from twilio.base.exceptions import TwilioRestException
from twilio.http.http_client import TwilioHttpClient
from twilio.jwt.access_token import AccessToken
from twilio.jwt.access_token.grants import VoiceGrant
from twilio.rest import Client

from companion_gateway.telephony.config import TwilioSettings


class TwilioClient:
    def __init__(self, settings: TwilioSettings):
        self.settings = settings
        self.client = Client(
            settings.account_sid,
            settings.auth_token,
            http_client=TwilioHttpClient(timeout=10, max_retries=0),
        )

    def token(self, identity: str) -> str:
        token = AccessToken(
            self.settings.account_sid,
            self.settings.api_key_sid,
            self.settings.api_key_secret,
            identity=identity,
            ttl=self.settings.token_ttl_seconds,
        )
        token.add_grant(VoiceGrant(incoming_allow=True))
        return str(token.to_jwt())

    async def inspect_child(self, sid: str) -> dict[str, Any]:
        call = await asyncio.to_thread(self.client.calls(sid).fetch)
        return {
            "account": call.account_sid,
            "parent": call.parent_call_sid,
            "to": call.to,
            "status": call.status,
        }

    async def finish(self, parent_sid: str) -> None:
        try:
            await asyncio.to_thread(self.client.calls(parent_sid).update, status="completed")
        except TwilioRestException as error:
            if error.status == 404:
                return
            if error.status != 400:
                raise
            call = await asyncio.to_thread(self.client.calls(parent_sid).fetch)
            if call.status not in {"completed", "busy", "failed", "no-answer", "canceled"}:
                raise

    async def stream(self, parent_sid: str, url: str, name: str) -> str:
        stream = await asyncio.to_thread(
            self.client.calls(parent_sid).streams.create,
            url=url,
            track="both_tracks",
            name=name,
        )
        return str(stream.sid)


__all__ = ["TwilioClient"]
