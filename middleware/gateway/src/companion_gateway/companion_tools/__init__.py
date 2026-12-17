"""The companion's tool operations, served at ``/api/v1/companion-tools/*``.

Port of ``optum-financial-aa-pilot/backend/companion_tools`` (REQ-C3): the
one backend module this console lacked. CES's sandboxed Python tools call
these routes with a Google OIDC identity token from the CES service agent,
so a member lookup or a workflow snapshot resolves against a conversation
this deployment actually owns, instead of the pilot's.
"""

from __future__ import annotations
