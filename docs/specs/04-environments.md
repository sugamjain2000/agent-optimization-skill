# 04 · Environments (REQ-H1, H2, H3)

The Cloud Run path does not exist yet (`deployment/cloud-run/README.md`
records settings, not a service). This spec makes the tooling
environment-safe now so the first deploy does not ship a CES app pointing at
a laptop.

## H1 — the public base URL is named configuration

**Today.** `demo-build/demo-example/03-build/live-companion/configure/tools-app/environment.json` holds the
tunnel hostname (`https://gecx-aa.losoapps.com`) and is committed; `app.json`
references the same value. The backend's audience is already env-driven
(`CONSOLE_COMPANION_TOOLS_AUDIENCE`).

**Change.** Replace the committed `environment.json` with
`environments/<name>.json` files — `dev.json` (tunnel) and
`cloud-run.example.json` (placeholder origin) — and gitignore
`environment.json` itself. A small `demo-build/demo-example/03-build/live-companion/configure/tools-app/push.py`
(stdlib, PEP 723) takes `--env <name>` and `--app <resource>`, renders
`environment.json` from the chosen file, runs `cxas lint`, `cxas push
--overwrite`, then `verify.py`, and deletes the rendered file. The README's
push procedure points at it. The backend's own config stays as it is (already
named env).

## H2 — refuse loopback and private URLs

**Change.** `push.py` refuses (exit 2, naming the value) any environment URL
whose host is `localhost`, `127.0.0.0/8`, `10/8`, `172.16/12`, `192.168/16`,
`::1`, `*.local`, or whose scheme is not `https`. The same check guards the
backend at boot for `CONSOLE_COMPANION_TOOLS_AUDIENCE` when
`[companion_tools] enabled` and the profile is not `local`
(`runtime/composition.py`, fail-loud like the existing half-config checks) —
a Cloud Run container configured with a tunnel or loopback audience refuses
to start and says why.

**Tests.** `push.py` URL guard as pure functions (accept/refuse table);
composition test: non-local profile + loopback audience → boot refuses with
the value named.

## H3 — one CES app and one subscription per environment

**Change.** Each `environments/<name>.json` names its own CES app
(`optum-financial-companion-tools-2` for dev; `optum-financial-companion-tools-cr`
placeholder for Cloud Run) and its own Pub/Sub subscription pair for
`CONSOLE_PROVIDER_PULL_SUBSCRIPTIONS`; `push.py` refuses `--app` values that
do not match the chosen environment's app. Document the provisioning recipe
for a new environment in the README: topics + subscriptions (`gcloud`),
conversation profile 2 (`companion-cli attach`), CES app push, companion
repoint (`companion-cli push`) — commands, not prose. Creating the Cloud Run
environment itself is deploy-time work and out of scope here.

**Verified when.** `push.py --env dev` reproduces today's live app
byte-for-byte (`verify.py` passes); `push.py --env cloud-run.example` refuses
with the placeholder named; a boot with `profile=cloud-run` and a loopback
audience refuses.
