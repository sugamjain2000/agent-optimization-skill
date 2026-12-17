"""Surface composition metas stamped into served HTML.

The deployment's ``[surface]`` table and the build's ``assist_view`` default
compose each page before hydration: every ``*.html`` the gateway serves
carries the closed ``gecx:*`` registry as ``<meta>`` tags inside ``<head>``
(spec: uim-connector-transport). Values come from typed configuration, so the
stamped strings are always safe literals — no escaping or template engine is
needed.
"""

from __future__ import annotations

import re
from typing import Literal

from companion_gateway.config import SurfaceConfig

_HEAD_OPEN = re.compile(r"<head[^>]*>")

COMPANION_UI_META = "gecx:companion-ui"
COMPOSERS_META = "gecx:composers"
SEATING_META = "gecx:seating"
TRANSPORT_META = "gecx:transport"

def surface_metas(
    surface: SurfaceConfig,
    *,
    companion_ui: Literal["uim", "react"],
) -> dict[str, str]:
    """The ``gecx:*`` tags every served page carries, in stamped order.

    Companion-ui rides the same transport as the rest even though its resolver
    already knows the build default: a consumer serving a different
    composition reaches it without rebuilding.
    """

    return {
        COMPOSERS_META: surface.composers,
        TRANSPORT_META: surface.transport,
        SEATING_META: surface.seating,
        COMPANION_UI_META: companion_ui,
    }


def stamp_surface_metas(html: str, metas: dict[str, str]) -> str:
    """Insert the metas immediately inside ``<head>``; a page without one is unchanged."""

    match = _HEAD_OPEN.search(html)
    if match is None:
        return html
    tags = "".join(f'<meta name="{name}" content="{value}">' for name, value in metas.items())
    return html[: match.end()] + "\n    " + tags + html[match.end() :]
