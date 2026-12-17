# Consumers

See the [Companion source map](../README.md) for ownership and current acceptance.
GECX Demo Console owns Companion Kit. AA consumes a pinned export and retains
its application, gateway, and standalone Replay distribution.

This repository is the upstream of the Agent Assist gateway
(`middleware/gateway`), application hosts, and the companion design library
(`demo-build/`). A consumer is a repo that wants a
Companion-driven demo without rebuilding this machinery. It vendors a trimmed
copy of it with `repo-tooling/distribution/vendor.py`, the same pattern
`cxas-session`'s `scripts/vendor.py` uses for the CXAS session gateway and
client. See `.adlc/spec/companion-design-library.md` ("Consumer contract")
for the contract this implements.

## Ownership and source provenance

[GECX Demo Console](https://github.com/cloud-gtm/gecx-demo-console/tree/main/companion-kit)
owns the Kit's live client, replay interface, and native Google UIM adapters.
AA's `companion-kit.toml` records the GECX source commit and managed inventory;
`middleware/client/companion-kit.source.json` carries that provenance into the
existing AA application and replay exports. AA owns its gateway and Replay
application/service. Each downstream application's `aa-companion.toml` still
records its selected AA units and commit; do not duplicate those pins in an
upstream status table. A customer
may also clone this repository and build directly in its numbered `demo-build/`
workflow without using the vendor tool.

The Optum pilot remains a candidate for adopting this distribution; the
migration guide below describes that path, not a completed adoption.

The original extraction used an inert Optum source snapshot at
`00ecc16670e232ec8131a061e3b25f344f58e76a` (captured 2026-08-27). That copy was
removed on 2026-09-07 when this repository became the upstream. The
[extraction assessment](../../.adlc/roadmap/optum-leave-behind-extraction.md)
and implementing commits retain detailed provenance. Customer configuration
and business data belong in the customer's own repository.

## Updating AA's Kit consumer

Run from the AA root:

```bash
uv run --no-project python repo-tooling/distribution/companion-kit.py check
uv run --no-project python repo-tooling/distribution/companion-kit.py check --verify-source
uv run --no-project python repo-tooling/distribution/companion-kit.py sync --ref <GECX-commit>
```

The normal check invokes the exported GECX checker against the committed
receipt without GitHub access. It is part of `make check`'s distribution lane.
The source check fetches the exact GECX commit and verifies the receipt and
bytes against its Git archive. Sync fetches the selected commit and runs its
source-owned exporter. It refuses edited, added, or deleted managed files;
review and upstream local fixes before deliberately using `--force`.

Use `--source /path/to/gecx-demo-console` for a local source checkout, or
`KIT_SOURCE=/path/to/gecx-demo-console make check` for local source verification
in the distribution lane. Commit the receipt and refreshed package together.
AA-specific gateway-schema and golden-recording tests live under
`frontend/src/kit-consumer/`; they remain outside the managed package.

New applications that need only Companion Kit adopt GECX's exporter directly.
The profiles below remain available for AA's full application and independent
Replay consumers; their selected Kit bytes and provenance come from GECX.

## Adopting AA's application or Replay distribution

**The consumer refreshes itself.** It never needs a checkout of this
repository beside its own: it fetches the commit its manifest pins, depth 1,
into a temporary directory and runs *that checkout's* copy of the vendor tool
against its own root. This repository runs nothing for a consumer and does not
need to know its consumers exist.

**1. `init` once**, from a checkout of this repository, to write the
consumer's manifest:

```bash
uv run --no-project python repo-tooling/distribution/vendor.py init --consumer <consumer path> [--units client]
```

`init` reads the upstream URL from that checkout's `origin`, so it works from
a fetched pin too, as long as the fetch named a remote.

**2. Refresh from the pin** thereafter, in the consumer, with nothing on the
box but `git` and Python 3.11+:

```bash
url=$(sed -n 's/^upstream = "\(.*\)"$/\1/p' aa-companion.toml)
commit=$(sed -n 's/^commit = "\(.*\)"$/\1/p' aa-companion.toml)
tmp=$(mktemp -d); trap 'rm -rf "$tmp"' EXIT
git init -q "$tmp"
git -C "$tmp" remote add origin "$url"
git -C "$tmp" fetch -q --depth 1 origin "$commit"
git -C "$tmp" checkout -q FETCH_HEAD
python3 "$tmp/repo-tooling/distribution/vendor.py" sync  --consumer .
python3 "$tmp/repo-tooling/distribution/vendor.py" check --consumer .
```

Consumers wrap that in their own `make vendor-sync` / `make vendor-check`:
`gecx-executive-demo` through a small component script, `aa-companion-voice-pilot`
inline in its Makefile. To take a newer upstream, edit `commit` in the manifest
and run `vendor-sync`: the fetch brings the new pin, and a copy that differs
from it (a local fix, or simply the previous pin's content) is reported as a
local edit, so that refresh takes `--force` once the fix in it has been
re-applied or dropped.

### Units

| Unit | Sources at this pin | Default destination |
|---|---|---|
| `middleware` *(default)* | `middleware/gateway`, `middleware/client`, `replay/service` | `vendor/aa-companion/middleware/{gateway,client,replay}` |
| `library` *(default)* | `demo-build/reusable-assets` | `vendor/aa-companion/library` |
| `hosts` *(default)* | `frontend/src/{cockpit,hosts,state,media,api,baseline,design-system-gecx,styles}` | `vendor/aa-companion/hosts/<name>` |
| `client` | `middleware/client` | `vendor/aa-companion/client` |
| `replay` | `replay/{client,models,service}` | `vendor/aa-companion/replay/{client,models,service}` |
| `replay-hosts` | `replay/hosts` | `vendor/aa-companion/replay/hosts` |

`--units` defaults to the three marked above. `client` is the Companion Kit
alone, for a consumer running its own backend and host: it takes no gateway and
no Replay service. It carries `src/`, portable `tests/`, `testing/`, `tools/` (the portable
native-UIM replay smoke suite), `package.json`, its lockfile, `tsconfig.json`, `eslint.config.js`,
`README.md`, `companion-kit.source.json`, and `.node-version`, and leaves the Kit's authoring-side neighbours upstream
(`AGENTS.md`, `docs/`, `examples/`, `Makefile`, and `template-ui/`). Because
`middleware` already carries `middleware/client`, the two units are mutually
exclusive, as `hosts`/`replay-hosts` and `middleware`/`replay` are.

### What each command does

- **`init`** writes `aa-companion.toml` at the consumer's root: the upstream
  repository URL (`git remote get-url origin`), the commit `init` ran at,
  the units selected, a `package` field the consumer fills in with their own
  package id once they have one, and a `[paths]` table recording exactly
  where each unit's sources land. Edit `[paths]` by hand before the first
  `sync` if a destination needs to move; `sync`/`check` always follow what
  the manifest says, not a hardcoded layout.
- **`sync`** vendors from a `git archive` of the running checkout's `HEAD`
  (not its live working tree, which routinely carries in-flight uncommitted
  work) and records that commit. Run from a fetched pin, `HEAD` *is* the
  pinned commit, so the manifest keeps the pin it was given, along with its
  `upstream` URL. It refuses if anything under a vendored path in the
  consumer differs from what the manifest's pinned commit put there (a local
  edit) unless you pass `--force`. It never touches the consumer's own
  `pyproject.toml`, `package.json`, or anything outside the paths it owns.
- **`check`** re-archives both the manifest's pinned commit and the running
  checkout's `HEAD`, and prints two reports: files that changed here since
  the pin (upstream has moved; nothing to fix, just to know; always empty
  when run from the fetched pin), and files that differ between the pin and
  the consumer's actual copy (drift: a local edit, or a sync that never
  ran). Exit code is non-zero only on the second: unaddressed consumer-side
  drift.

`node_modules/`, `.venv/`, `__pycache__/`, any `packages/` directory, and the
replay suite's run output (`results/`, `test-results/`, `.cache/`) are never
vendored and never counted as drift: a consumer installs its own dependencies,
runs its own suites, and supplies its own customer build.

### Byte-identical, and the package name

A vendored path is a **byte-identical copy of its pin**, produced by this
tool, never by hand: hand-trimming was the single largest source of drift
across the ten consumers surveyed for `cx-agent-demo-console`'s decision 0001.
A consumer *may* fix a copy when a demo needs the fix before this repository
has it; that shows as drift in `check`, the next `sync` overwrites it, and the
fix is re-applied, dropped, or upstreamed then.

The package name is **not** adapted on the way in. The copy keeps
`@gecx/companion-kit`; a consumer whose own imports use another name aliases it
(its bundler's `resolve.alias`, or the dependency key it installs the local
folder under) or renames its imports. Editing the copy's `package.json` puts
that file permanently in drift and breaks the one thing a pin is for.

## Voice pilot

`aa-companion-voice-pilot` (loso-code) takes the `client` unit and nothing
else: it runs its own backend and cockpit host. Its manifest maps
`middleware/client` to `companion-kit`, where its imports already point, and
records the pin. `make vendor-sync` and `make vendor-check` in the pilot run the
flow above.

## Companion Replay profile

Select `replay,library,replay-hosts` for recorded click-throughs and timed replay. The `replay`
unit includes the canonical client reducer, recording validation, Google UI
module adapter, and Python recording/event DTOs. Its Python package initializers
are inert. `replay-hosts` contains the shared cockpit, recorded React view,
Google module iframe, player controls, and their explicit source dependencies.
The full console retains its live client and gateway in the existing units.

| Source projection | Default consumer path | Public entry |
|---|---|---|
| `replay/client` | `vendor/aa-companion/replay/client` | `@gecx/companion-kit/replay`, `/uim`, `/assistant-ui/state` |
| `replay/service` | `vendor/aa-companion/replay/service` | `companion-replay` compiler, immutable HTTP service and CLI |
| `replay/models` | `vendor/aa-companion/replay/models` | `companion_gateway.calls.recording`, `companion_gateway.events.models` |
| `replay/hosts` | `vendor/aa-companion/replay/hosts` | `src/hosts/guided/RecordingPlayer.tsx` |

Use the profile after its source changes are committed upstream; `sync` reads
only `HEAD`, including the source-owned projection manifests. An uncommitted
working-tree copy is a scratch build, never a pinned vendor sync.

```bash
uv run --no-project python repo-tooling/distribution/vendor.py init --consumer <consumer path> --units replay,library,replay-hosts
```

That consumer then refreshes itself from its pin like any other, with the
fetch above.

A manifest cannot select both `middleware` and `replay`, both `hosts` and
`replay-hosts`, or both `middleware` and `client`. Destinations must stay
inside the consumer and cannot overlap.
The runtime, DTOs, adapters, and host source share the manifest's one commit.

The consumer adds its local `replay/client` directory as the
`@gecx/companion-kit` dependency. This projection exports `/replay`, `/uim`,
and the state-fed `/assistant-ui/state` binding used by the recorded React view.
The binding keeps the host's message conversion and provenance; React hosts
provide the optional React and assistant-ui peers. The projection has no
package-root, React-provider, or live-client export. Install `replay/service` and its sibling `replay/models` with `uv sync` from
the service directory. The service packages its canonical DTO projection and
admission catalog into its wheel. DTO-only consumers may install `replay/models`,
whose sole runtime dependency is Pydantic. The full `middleware` unit also
includes the sibling Replay service dependency so its optional Replay router
installs from the same pin; live Kit remains a separate runtime entrypoint.

`PresentationPlayer` is exported at `src/hosts/replay/presentation/PresentationPlayer.tsx`.
It accepts the same cockpit host slots plus `script`, validated `presentation`,
saved `replayId`, `displayName`, optional `demoItems` and `onSelectDemo`.
For journey controls that need the current summary or must pause the recording,
call `usePresentationPlayback(script, presentation)` once in the host and pass
that value to `PresentationPlayerView` from the same module. Its `assist.summary`
and `throughSequence` describe only the revealed prefix. End pauses that clock;
the host owns its separate journey state. Restarting a recording does not reset
the host's ended journey or real customer context. Do not mount a second player
hook to inspect the first one's position.
Use `parsePresentation` from the adjacent `validation.ts` before mounting it.
Use the exported `loadReplayLibrary` and `loadReplayArtifact` from
`src/hosts/replay/replayApi.ts` for the validated same-origin HTTP boundary. The
consumer supplies demo selection; the player has no live API dependency. Include the chosen pack directories and their
library JSON in the build, then start the projected service with `--library`.
Do not regenerate manifest UUIDs during builds. See the [author guide](companion-replay.md#author-a-timed-replay).

`RecordingPlayer` accepts a compiled `script`, optional `initialPosition`
(`0` or the opening at `-1`), explicit `customer`/`customerVisible` data, and the
cockpit slots; its assist column is the React `ReplayAssistPanel`.
`RecordingPlayerView` accepts the same presentation
props plus an existing `useGuidedDemo` playback value for hosts that keep the
cursor above other modes. Both use one canonical prefix and expose recorded
approval only when the next checkpoint contains that execution's running and
completed events.

`ReplaySurface` is the vendored engine a consumer mounts — it owns library
fetch, artifact load, the UIM-runtime probe, the demo selector, named errors
and retry, then renders the cockpit for the resolved `gecx:companion-ui`
permutation. On `uim` it mounts `ReplayUimCockpit`: the same cockpit driven
by the real Google UI module, which fills the assist column, never the whole
stage — the CRM panel, transcript, and call-controls transport are part of
the contract, and a session failure renders inside the assist column while
the cockpit stays up. A consumer supplies the declared cockpit slots
(`header`, `footer`, `contextPanel`, `customerPanel`, `presentationFocus`,
`banner`), `navigationExtra` for transport additions such as journey
actions, and `sessionKey` to remount per journey. A host that keeps journey
state above the player can mount `ReplayUimCockpitView` directly with its own
`useGuidedDemo(script, descriptor.initialPosition)` value — never a second
fold. One cursor drives both sides: tape beat `i` is recording checkpoint
`i`, so the guided transport's advance/back/restart fold the transcript and
seek the tape together, and a playing tape advances the transcript
checkpoint by checkpoint. Composition is shipped, not assembled: a consumer
composing the module into its own stage, or carrying a private copy of this
host, is off-contract — the binding spec is the
[consumer contract](../requirements/consumer-contract.md), which vendors with
this unit as `contract/consumer-contract.md`, on top of the
[cockpit presentation requirements](../requirements/cockpit-presentation.md).
The choice between the React cockpit and the UIM cockpit is the
`gecx:companion-ui` surface permutation — a declared deployment decision,
never a runtime fallback or an in-app toggle.

The consumer resolves the source alias `@/` against `replay/hosts/src`, supplies
React/assistant-ui and the existing frontend dependencies, and applies its own
Tailwind entry, semantic token aliases and generated theme. The portable closure
uses the host's single assistant-ui install: deduplicate React, React DOM and
`@assistant-ui/react` in the bundler, and map the latter to the host's
`node_modules/@assistant-ui/react` in TypeScript `paths` when source packages
are outside that host's module-resolution tree.

The portable closure contains no global stylesheet or second theme. Include
its `src` in Tailwind source scanning; provide the standard shadcn semantic color/radius tokens,
`--scrim`/`--scrim-foreground`, GECX typography and elevation tokens. Console’s
`frontend/src/styles` shows a complete standalone host implementation. When the consumer already owns an
`@/` alias, configure resolution for the vendored imports explicitly; do not
silently resolve them to unrelated application components.

For Google UI modules, the in-page replay frame (`companion-replay-uim.html`
and `replay-frame.ts`) is removed: the fabricated event bus it drove is
deleted. The `replay` unit's service carries `companion_replay/uim_runtime` —
a replay-local notifier, token mint and proxy implementing the same connector
contract the live gateway serves (see [uim-transport.md](../reference/uim-transport.md)) —
and `replay/hosts` carries `ReplayUimCockpit`, which mounts the real
`<agent-assist-companion-agent>` element through `mountUim` inside the
cockpit's assist column. The consumer
composes the runtime in its own API (token, proxy, tape controls, Socket.IO
mount) exactly as `gecx-executive-demo`'s `shell/api/src/main.py` does.
React-only playback does not load the Google scripts. Google module scripts
and fonts require CDN access.

The source closure is listed in
[`repo-tooling/distribution/replay-hosts-files.json`](../../repo-tooling/distribution/replay-hosts-files.json).
`make replay-vendor-check` audits its runtime and type imports, then materializes
a scratch consumer and type-checks against only the slim client package. It is
the `distribution` lane of `make check` and `make ci`. `verify/replay_uim.py`
separately rehearses the actual Google CDN component without a gateway; it is
an opt-in network check, never a make target.

## What a live consumer supplies

Vendoring covers the machinery, not the demo. A consumer additionally
provides:

- **A customer build** under `demo-build/03-build/`: `front-end/`,
  `live-companion/` and `companion-replay/`. Requirements and design live in
  `demo-build/02-spec/`; rehearsal artifacts live in `04-review/`.
  See [build loading](demo-build.md) for the validated input files.
- **Local environment files** under live `configure/environments/` and
  `demo-build/05-deploy/environments/`: real project/companion/tools-app/
  subscription ids, gitignored, mapped the way
  `demo-build/demo-example/05-deploy/environments/dev.example.json` shows in
  placeholder form. No live resource id belongs in a vendored path or in
  the package itself.
- The `package` field in their own `aa-companion.toml`, once their package
  exists, so `check` and a future reader can tell which package the vendored
  middleware is actually driving.

## The one-version rule for middleware

`middleware/gateway` and `middleware/client` are vendored, and re-vendored,
together, never independently. Both currently sit at `0.1.0`
(`middleware/gateway/pyproject.toml`, `middleware/client/package.json`); a
consumer that has synced part of one against an older or newer sync of the
other has an unsupported pairing, the same rule `cxas-session` applies to
its gateway/client pair. If a consumer needs to diverge from one file inside
a vendored path, that is a decision to make loudly (name it in their own
docs, not silently), not something `vendor.py` tracks for them today.

## Optum pilot migration guide

`optum-financial-aa-pilot` (`.adlc/spec/companion-design-library.md`,
"Consumer contract") is the first candidate consumer. It carries its own
`backend/`, `companion-kit/`, and `frontend/` from an older lineage; L8 makes
vendoring from here possible, but whether and when the pilot re-bases on
this repository is the pilot team's decision (see that spec's "Open
questions").

Cymbal Health's use cases are the Optum pilot's own user stories
(`customer-inputs/google-assist-user-stories.md`), generalised to a member-
services line and stripped of Optum-specific systems. This table is the
pilot's map from its stories onto the package it would build in
`demo-build/03-build/` once it vendors:

| Pilot story | Cymbal Health use case | Kept because |
|---|---|---|
| US-3 Card denials | `declined-card` | the first golden; the live run this repo already makes |
| US-4 Card status and lifecycle | `card-status-reissue` | card reissue is the confirm-gated tool |
| US-5 Balance and funds; US-6 Deposits | `balance-and-deposits` | one card, two facts |
| US-7 Documentation and claims support | `claim-documentation` | the SOP stepper |
| US-11 Fraud suspension; US-12 Unsubstantiated-claim suspension | `suspension-fraud` | the clinical-adjacent boundary: report, never assert |
| US-9 Transcript summary; US-10 Case creation | `summary-and-case` | wrap-up, summary, duplicate case check |
| US-1, US-2 insights engine; US-8 group configuration | dropped | Optum's data platform, not a Companion behaviour |

Adopting means: vendor `middleware` and `library` (and `hosts` if the pilot
wants the click-through/paired hosts as well), then build
`demo-build/03-build/` from the numbered `demo-build/` workflow the way
`demo-build/demo-example/` was built, using the six kept use cases above as
the register's sections, instead of carrying its own bespoke Companion and
tools-app code forward.

## Source layout and existing consumer pins

The `library` vendor unit and manifest key remain stable. For new source pins,
they resolve to `demo-build/reusable-assets/`; older pins resolve to
`demo-build/library/` or the original `library/`, whichever exists at that pin.
This unit now contains optional instruction, guidance and tool patterns.
Build instructions and review templates stay in the upstream numbered workflow;
they are not part of this content unit. Existing consumer manifests and local
edit detection retain their behavior. The editable demo requirements live in
[demo-build/02-spec/requirements.md](../../demo-build/02-spec/requirements.md).

Replay admission data lives in `middleware/replay/recording-shapes/` and is
packaged with the Replay service. Installed package paths remain unchanged.
The vendor tool also supports the old catalog location when reading older pins.
