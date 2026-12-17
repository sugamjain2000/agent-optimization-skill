# Modernization specs execution (`post-call-firestore-and-llm-judge`, `simplify-react-companion-kit`, `remove-shadow-workflow-engine`)

- **Goal:** Deliver all three modernization specifications (`post-call-firestore-and-llm-judge`, `simplify-react-companion-kit`, and `remove-shadow-workflow-engine`) in verified vertical slices with `make check LANES=all` green.
- **Finish:** Requirements `58`, `59`, `60`, `61`, and `62` verified in `.adlc/deliverable/requirements.md`, all three specs marked `complete`, and `make check LANES=all` exiting `0`.
- **Authority:**
  - **May:** Add `middleware/gateway/src/companion_gateway/judge/`, simplify `provider_events/normalizer.py` and `middleware/client/src/core/`, remove `uim/workflows.py` and shadow workflow machinery across gateway/demo-build/tests.
  - **Must not:** Introduce any import or coupling between `uim/` and the vanilla React (`kit/` / `middleware/client/src/core/`) stack.
- **Current state:**
  - **Active slice:** Slice 1 (`post-call-firestore-and-llm-judge`), then Slice 2 (`simplify-react-companion-kit`), then Slice 3 (`remove-shadow-workflow-engine`).
  - **Blocker:** None.
