"""Call-bound synthetic member context for the companion's tool operations.

Mirrors the pilot's ``synthetic.py``: a strict Pydantic model, loaded once
through an ``lru_cache``'d loader, over a small checked-in JSON file. The
file itself is no longer beside this module — it lives in the selected
demo package's ``fixtures/members.json`` (companion-design-library L2);
``DIRECTORY_PATH`` is loader-provided instead of a fixed sibling path. Every
fact in it is fabricated for this demo; no source ref, name, or account
resolves to a real person.
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

from companion_gateway.companion_tools.models import MemberDirectory
from companion_gateway.demo_build.loader import current_member_directory_path

DIRECTORY_PATH: Path = current_member_directory_path()


@lru_cache(maxsize=1)
def member_directory() -> MemberDirectory:
    with DIRECTORY_PATH.open(encoding="utf-8") as handle:
        return MemberDirectory.model_validate(json.load(handle))
