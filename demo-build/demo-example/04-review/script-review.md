# Benefits consultation script review

- Reviewed inputs: [intake](../01-intake/replay-brief.md), [R1–R6 and design](../02-spec/replay.md), [standing requirements](../../02-spec/requirements.md), and [presenter](../02-spec/presenter.md).
- Candidate: Template acceptance revision; this review and its inputs are committed together.
- Result: Ready to build; the implemented example has also passed browser rehearsal in both renderers.

| Script passage / requirement | Finding and consequence | Blocks build? | Correction and recheck result |
|---|---|---|---|
| Presenter Notes; R5 workflow visibility | Renderer-specific workflow presentation was not explained. Google native guidance and the workflow supplement must not be represented as the same native surface. | Yes, resolved | Presenter Notes identify the persistent host workflow supplement in the Google view. Browser assertions and screenshots verify the visible four-step strip. |
| Appointment confirmation; R4 | The pending preview extends below the panel at rest, so visibility during the scripted confirmation required verification. | No | Browser verification shows the Approve control in the viewport during execution. No approval implementation change was needed. |

## Coverage and trap checks

The intake asks for a consultation move and preparation help. The script stays
within that administrative request. It does not introduce clinical advice or
pretend the synthetic policy is a real health-plan policy.

R1 and R2 appear in the questions about other appointments and uploaded documents.
The policy excerpt supports both answers; the agent asks Companion before replying
about preparation. R3's lookup precedes the time offer. R4 separates member
agreement, agent confirmation and the returned result before the spoken outcome.
R5 follows the four procedure steps; R6 opens Summary empty, requests creation
and reviews the displayed result without claiming a saved record.

The standing knowledge, process, tool, workflow, reactive, continuity, controlled
change and closing requirements each support those customer needs. No approval
is added to knowledge review or the read-only lookup. Caller questions introduce
information before the agent uses it. The presenter rows distinguish spoken
conversation, assistance, the agent's private inquiry and screen actions.

No narrative or unsupported-capability finding remains. The workflow implementation
finding passed [browser review](replay.md). This accepts the fictional Replay;
it does not establish live provider behavior.
