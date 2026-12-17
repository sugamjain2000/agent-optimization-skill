# Replay: one turn per click

Make manual **Next** advance one conversation turn and pause. In the hosted
Cymbal replay, clicking while an agent reply is animating finishes that reply
and starts the following customer request, making one click appear to send both.
Animation timing should not change how far a click advances the conversation.

## Known constraints

- Keep the next customer request behind a separate click.
- Preserve explicit **Play** for continuous playback.
- Apply the behavior to recorded Replay with either assistance renderer.

## Open questions

- During an animation, should **Next** finish only the current turn, or stay
  disabled until that turn is complete?
