# Delegate live Companion authoring and cloud push to `companion-sdk` (retain `telephony` in console)

Narrow `agent-assist-demo-console` so `companion-sdk` (`~/Projects/tooling/companion-sdk`) owns declarative `companion.yaml` authoring, cloud sync, and 3-actor evaluations, while `agent-assist-demo-console` retains ownership of **Custom React vs. UIM Agent Desktop comparison (`gecx:companion-ui = react | uim`), `companion_replay`, `CueService`, and `telephony` (`twilio_phone`) + `browser_microphone`**.

## Approved Boundaries

- **Live Companion Authoring & Push (`demo-build/03-build/live-companion/push/scripts/`) delegated to `companion-sdk` (`done`):** Removed the 2,422 lines of v0 `sync.py`, `push_tools.py`, `verify_tools.py`, and their test suites superseded by `companion-sdk`.
- **Telephony (`twilio_phone`) retained in `agent-assist-demo-console`:** Decided 2026-09-24 that `agent-assist-demo-console` retains ownership of `middleware/gateway/src/companion_gateway/telephony/`.
