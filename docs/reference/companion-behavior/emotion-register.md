# Emotion register: use the platform's own signal

> Retained behavior note; content review pending. Check the current provider
> contract and implementation before treating an observation as a guarantee.

The Companion edition of `cx-agent-demo-console/library/tools/emotion-register.md`.
CX's version is a `before_agent` classifier writing `emotion_state` so an
instruction can pick a matching voice tag — written up, not recommended,
because it's an extra inference on the hot path and a wrong tag is worse
than no tag.

A Companion Agent never speaks, so there is no voice tag to select and no
hot-path latency argument to make either way. The skepticism carries over
for a different reason: Google already computes a sentiment signal
server-side, so a package that wants one has no reason to build a second
classifier of its own.

## What exists already

`docs/reference/event-contract.md` documents a real `sentiment` surface —
`companion.surface.upsert` / `sentiment`, "Score −1..1 +
POSITIVE/NEUTRAL/NEGATIVE" — as part of the same wire contract every other
guidance card and tool result rides. Its own "What the demo profile
actually emits" section states plainly that sentiment is **not** configured
on the profile this repository's twin runs today.

## If a package wants this

Wire the platform's own `sentiment` generator on the conversation profile
before writing anything custom. This is the one place in the whole library
where the CX pattern's caution ("prove it on one use case first") points
toward adopting a real capability rather than avoiding a bespoke one — the
risk CX was guarding against (a wrong tag sounding worse than no tag) was
about inventing a classifier, not about the platform's own computed score.
Nothing in this library builds or fixtures a custom emotion classifier for
a Companion package, and nothing should, while the real surface sits
unused.
