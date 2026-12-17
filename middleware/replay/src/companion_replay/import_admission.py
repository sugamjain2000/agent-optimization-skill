"""Reviewed-capture admission for immutable imported recordings."""

from hashlib import sha256

from companion_replay.evidence import ShapeCatalog


def validate_imported_recording_admission(raw: bytes, *, catalog: ShapeCatalog) -> None:
    """Accept only exact original bytes of the checksummed real source capture.

    Reviewing a complete recording for import is separate from admitting its
    individual shapes for reusable authoring. The original capture includes all
    sequences; changing even its formatting requires a new reviewed admission.
    Custom story content belongs in the authored compiler path instead.
    """
    if sha256(raw).hexdigest() != catalog.source_sha256:
        raise ValueError(
            "recording: requires reviewed recording admission; import the exact original "
            "catalog capture or review and admit the new capture before serving it"
        )
