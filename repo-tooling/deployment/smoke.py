"""Exercise the assembled template image, including its compiled Replay library."""

import json
import time
from urllib.error import HTTPError, URLError
from urllib.request import urlopen

BASE = "http://127.0.0.1:8080"


def get(path: str) -> bytes:
    with urlopen(BASE + path, timeout=5) as response:
        assert response.status == 200, path
        return response.read()


for attempt in range(30):
    try:
        ready = json.loads(get("/api/readyz"))
        break
    except (URLError, TimeoutError):
        time.sleep(1)
else:
    raise RuntimeError("Container did not become ready")

assert ready["status"] == "ok"
assert ready["provider_configured"] is False
assert b'id="root"' in get("/")
assert b'id="root"' in get("/replay.html")
assert b"<html" in get("/companion-replay-uim.html")
assert json.loads(get("/api/v1/demo"))
library = json.loads(get("/api/replay/library"))
replay_id = library["defaultReplayId"]
assert json.loads(get(f"/api/replay/demos/{replay_id}/package"))["replayId"] == replay_id
assert json.loads(get(f"/api/replay/demos/{replay_id}/recording"))["events"]
for path in ("/console.config.toml", "/middleware/gateway/pyproject.toml", "/api/unknown"):
    try:
        get(path)
    except HTTPError as error:
        assert error.code == 404, path
    else:
        raise AssertionError(f"Unexpected public file: {path}")
print("Container smoke passed: template, Replay, native module page, API isolation.")
