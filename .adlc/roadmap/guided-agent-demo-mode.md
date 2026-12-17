# Guided Agent demo mode

Offer an agent-side Demo mode with Back and Advance controls, ordered card
builds, a current-step highlight, and progress. Reuse the existing mock
Companion Kit event path and cockpit. Live remains the default; shipped
leave-behinds still require a real configured Companion.

The [specification](../spec/guided-agent-demo-mode.md) defines deterministic
replay, source isolation, presentation targets, and acceptance checks.
The local frontend is implemented: `/guided.html?mode=demo`, 14 ordered
checkpoints, Back/Advance, current-target highlighting, and Restart. The
waiting-room Agent view links to it; the catalog includes the same host.
The default route remains Live-unavailable, with explicit Demo opt-in.
Demo source is consolidated under `frontend/src/demo-mode/`. Its
[configuration guide](../../frontend/src/demo-mode/README.md) covers the v1
pack schema, selected build, scenario authoring, and release checks. The
approved generic pack remains selected; changing scenarios requires no UI edits.
Validated live-session switching and paired acceptance remain deferred.
Backend extraction and the
[versioned Companion YAML follow-up](versioned-companion-agent-yaml.md)
remain separate work.
