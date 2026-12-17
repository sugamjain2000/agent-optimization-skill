"""Load canonical DTOs only from an explicit source root or packaged projection."""

import sys
from dataclasses import dataclass
from hashlib import sha256
from importlib import import_module
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path

from pydantic import BaseModel


@dataclass(frozen=True)
class CanonicalContract:
    recording_type: type[BaseModel]
    source_root: Path
    revision: str


def load_contract(*, source_root: Path | None = None) -> CanonicalContract:
    """No installed-package or sibling fallback; a missing projection fails startup.

    Local development and full Console composition pass the canonical source
    explicitly. An installed Replay wheel defaults to its projected DTOs.
    Imported modules must resolve to that same source root.
    """
    root = (source_root or Path(__file__).resolve().parent / "_canonical").resolve()
    # calls/__init__.py currently imports the live router/provider closure. Load
    # the unchanged DTO file directly, without executing that package initializer.
    recording_name = "_companion_replay_recording_" + sha256(str(root).encode()).hexdigest()[:16]
    modules = {
        "companion_gateway.events.models": root / "companion_gateway/events/models.py",
        recording_name: root / "companion_gateway/calls/recording.py",
    }
    for name, expected in modules.items():
        if not expected.is_file():
            raise ValueError(f"canonical DTO source missing: {expected}")
        loaded = sys.modules.get(name)
        if loaded is not None and (
            loaded.__file__ is None or Path(loaded.__file__).resolve() != expected.resolve()
        ):
            raise ValueError(f"canonical DTO source mismatch for {name}: expected {expected}")
    sys.path.insert(0, str(root))
    module = None
    try:
        for name, expected in modules.items():
            if name == recording_name:
                module = sys.modules.get(name)
                if module is None:
                    spec = spec_from_file_location(name, expected)
                    if spec is None or spec.loader is None:
                        raise ValueError(f"canonical DTO module cannot load: {expected}")
                    module = module_from_spec(spec)
                    sys.modules[name] = module
                    try:
                        spec.loader.exec_module(module)
                    except Exception:
                        del sys.modules[name]
                        raise
            else:
                module = import_module(name)
            if module.__file__ is None or Path(module.__file__).resolve() != expected.resolve():
                raise ValueError(f"canonical DTO source mismatch for {name}: expected {expected}")
    finally:
        sys.path.remove(str(root))
    revision = sha256(b"".join(path.read_bytes() for path in modules.values())).hexdigest()
    if module is None:
        raise ValueError("canonical recording DTO did not load")
    recording_type = getattr(module, "CompanionRecordingV1", None)
    if not isinstance(recording_type, type) or not issubclass(recording_type, BaseModel):
        raise ValueError("canonical recording DTO is missing its model class")
    return CanonicalContract(recording_type, root, revision)
