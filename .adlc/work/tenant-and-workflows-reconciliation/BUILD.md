# Tenant, Private GA Workflows, and Work-System Reconciliation

**Goal:** Reconcile `agent-assist-demo-console` to the current `loso-builds` work system and implement the 3 remaining feature specs ([customer-tenant-provisioning-and-hygiene.md](../../spec/customer-tenant-provisioning-and-hygiene.md), [companion-workflows-and-uim-delivery.md](../../spec/companion-workflows-and-uim-delivery.md), and [warm-handoff-audio-hardening-and-cymbal-seeds.md](../../spec/warm-handoff-audio-hardening-and-cymbal-seeds.md)) by porting hardened modules from `gecx-demo-console` and `external/aa-demo`.

**Finish condition:** Requirements `27`, `65`–`79` in [.adlc/deliverable/requirements.md](../../deliverable/requirements.md) are verified, all 4 specs in `.adlc/spec/` are `complete`, and `make check LANES="repo gateway replay kit frontend"` passes with exit code `0`.

**Authority:**
- **May:** Edit `middleware/gateway/`, `middleware/client/`, `frontend/`, `demo-build/`, `repo-tooling/`, `verify/`, and `.adlc/` in `agent-assist-demo-console`; read from `gecx-demo-console` and `external/aa-demo`.
- **Ask before:** Committing, pushing, or modifying live GCP resources.
- **Must not:** Modify `gecx-demo-console` or `external/aa-demo`.

**Current state:**
- **Active source:** Complete — all 4 specs (`65`–`79`, `27`) implemented and verified across `repo`, `gateway`, `replay`, `kit`, and `frontend` lanes, plus live Chromium Playwright verification (`verify/verify_localhost_console.py` 7/7 suites and `verify/replay_uim.py`).
- **Next action:** None (ready for PR / merge to `main`).
- **Blocker:** None.
