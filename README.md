# Agent Assist Demo Console

Build customer Agent Assist demonstrations with the full live Companion Kit
or scripted Companion Replay. The cockpit supports a custom React view and
Google UI modules.

Start in [demo-build/](demo-build/README.md): **01 Intake → 02 Spec →
03 Build → 04 Review → 05 Deploy**. Requirements and design share the spec stage.
The main build area is the fresh scaffold for a customer;
[demo-example/](demo-build/demo-example/README.md) contains worked examples.

| Location | What belongs here |
|---|---|
| `demo-build/` | Customer inputs, requirements, build content, review, deployment, and Cymbal vertical seeds (`demo-build/brands/{cymbal-bank,cymbal-mobile,cymbal-direct}`) |
| `frontend/` | Shared cockpit, paired waiting room (`RoomPreview`), and operator `BackplaneView` (`Surface Setup`, `A1`–`A10` readiness, `Call History & QA Judge`, `People & Invites`) |
| `middleware/` | Live Kit (`companion-gateway`), Replay service (`companion-replay`), and browser client (`@gecx/companion-kit`) |
| [repo-tooling/](repo-tooling/README.md) | Repository checks, 3-layer public hygiene gate, and source distribution utilities |
| [docs/](docs/README.md) | Platform contracts, references and consumer guidance |
| `.adlc/` | Platform design, deliverables, specifications, and implementation work |

## Run locally

Use the Node version in `.node-version` through `fnm`, and Python through `uv`.

```sh
make sync
make help
```

`make dev` starts the gateway and the console together against Agent Assist;
`make offline` starts them with Agent Assist unplugged. Open
`http://127.0.0.1:5173` (`/join.html` for the paired room & operator `Backplane`,
`/demo.html` for the director, or `/catalog.html` for fixture-based visual
review). `make replay` builds and serves independent Replay at
`http://127.0.0.1:8182/replay.html`. Author the starter story before rehearsing
it, or pass `BUILD_DIR=demo-build/demo-example/03-build` to use the worked
example. Reference Cymbal verticals (`cymbal-bank`, `cymbal-mobile`,
`cymbal-direct`) with inline CXAS Python tools and Private GA
`companionAgentWorkflows` live under `demo-build/brands/`.
See [Replay authoring and operation](docs/guides/companion-replay.md).

## Configuration, customer tenant mode, and verification

Customer content is selected with Make's `BUILD_DIR` or `CONSOLE_BUILD_DIR`;
the default is `demo-build/03-build`. See [build loading](docs/guides/demo-build.md).
The assist-view selector switches React (`WorkflowCard`) and Google UI modules
(`<agent-assist-companion-agent>`) within the same host; `/join-uim.html`
redirects to the paired host at `/join.html`.

[console.config.toml](console.config.toml) holds typed runtime defaults, with
memory storage and paired mode disabled. For a live paired deployment or
dedicated customer tenant (`AA_DEMO_TENANT`), start from
[the leave-behind configuration](configs/leave-behind.example.toml), supply
deployment-owned settings outside Git, and select it with `CONSOLE_CONFIG`.
When `AA_DEMO_TENANT` is set, the gateway enforces fail-closed tenant isolation,
3-tier RBAC (`caller` < `agent` < `admin`), and 7-day HMAC-SHA256 invite links
(`/invite/<token>`) with end-to-end email attribution on sessions and call
archives. See [deployment](docs/guides/deployment.md) and
[state and persistence](docs/reference/state-and-persistence.md).

`make check` and `make ci` run only the check lanes your diff against
`origin/main` touches; `LANES=all` runs every lane. These checks
do not establish live provider readiness. A check that needs something running
lives in `verify/` (`verify/verify_localhost_console.py`, `verify/replay_uim.py`)
and runs on its own, and `.adlc/findings.md` records what a Google service
actually did.

For platform work, start with the [source map](docs/README.md),
[specification index](.adlc/spec/README.md) and [roadmap](.adlc/roadmap/ROADMAP.md).
[Consumer distribution and provenance](docs/guides/consumers.md) explains source ownership
and version pins.

[Canonical repository](https://github.com/cloud-gtm/agent-assist-demo-console)
