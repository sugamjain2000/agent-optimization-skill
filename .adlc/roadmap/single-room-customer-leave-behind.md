# Single-room customer leave-behind

Keep Agent Assist Demo Console standalone, and add a hosted demo customers can
try after a meeting. Borrow Optum's waiting room and session/cookie/tab
hardening, reduced to one Caller and one Agent in one room. Separate browser
profiles provide the two audio legs. Keep our mature cockpit and styling.

The [assessment](optum-leave-behind-extraction.md) records the
source audit and frontend parity follow-up. The shared runtime, paired
authority, provider lifecycle, media, and cockpit integration are implemented
on the integration branch. Release work remains: the default memory profile
must prove clean reset on process replacement, while the optional Firestore
profile retains its emulator/restart acceptance gate.

## Known constraints

- Preserve one-presenter testing; no second person required for standalone.
- One shared BFF with the companion/runtime extraction, not a second backend.
- Do not copy customer data, three-instance UI, ops or UAT machinery.
- Default persistence is one process-local shared backend. It requires no
  Firestore access and intentionally resets the room when the process changes.
- Firestore is an explicit opt-in for restart recovery or retained history;
  selecting it also selects IAM, retention, emulator, and recovery work.
- Customer admission, neutral resources, and budget need approval before
  hosted/live acceptance. Retention approval is additionally required only for
  the durable Firestore profile.
