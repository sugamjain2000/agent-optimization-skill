# Agent Assist Demo for: Cymbal Health — Benefits consultation

## Demo Scenario and Context

Riley needs to move a Thursday benefits consultation. The human agent already
has Riley's member context. Riley asks whether other appointments will change
and whether the video call needs documents. The agent reviews the consultation
policy, asks Companion a pointed preparation question, checks availability and
offers Friday at 9:30 a.m. After Riley agrees, the agent confirms the change,
recaps the result and creates a conversation summary.

## Presenter Notes

- This worked Replay has passed [browser rehearsal](../04-review/replay.md)
  in both renderers. All policy and system results are fictional.
  No appointment system is called.
- Use the [example launch commands](../03-build/companion-replay/appointment-change/README.md).
  Select **Benefits consultation change** and the renderer being reviewed.
- Begin before the first turn. **Next** advances a turn or agent action;
  **Play** runs continuously. **Back** rewinds and **Restart** returns to the opening.
- In Custom UI, guidance appears within the active workflow. In Google UI
  modules, the persistent host workflow strip sits above native guidance.
  Follow the active step, then open the policy source,
  inspect **Tool history**, and show the **Assistant** and **Summary** tabs when cued.
- Caller and Agent rows are dialogue. Companion rows describe visible assistance;
  Agent Action rows are presenter cues, including the question directed to Companion.
- Only the appointment change requires confirmation. The summary is displayed
  for review; no external record is saved.

## Walkthrough

| Type | Says / does |
|---|---|
| Agent Action | Select **Next** to begin. |
| Caller | I need to move my benefits consultation. I cannot make Thursday morning. |
| Companion | Starts the workflow with **Understand the request**, using the existing member context. |
| Agent Action | Point out the active step and its guidance. Advance to the agent's reply. |
| Agent | I can help with the benefits consultation. Would Friday work for you? |
| Agent Action | Advance to Riley's question. |
| Caller | Friday would be better. Will moving it affect my other appointments? |
| Companion | Explains that the policy applies only to the benefits consultation. |
| Agent Action | Open the policy source and show the scope of the change. Advance to the response. |
| Agent | This change would apply only to your benefits consultation. Your other appointments would stay as they are. |
| Agent Action | Advance to the preparation question. |
| Caller | Do I need to upload any documents before the video call? |
| Companion | Moves to preparation guidance and attaches the consultation policy. |
| Agent Action | Advance to the agent's Companion inquiry: “Does the benefits consultation require uploaded documents, and what should the member prepare?” |
| Companion | Answers that no documents need uploading, Riley can bring benefit questions, and other appointments are unchanged. Shows the supporting policy. |
| Agent Action | Review the response in **Assistant**, then advance before using it with Riley. |
| Agent | You do not need to upload documents. Bring any benefit questions you want to discuss. |
| Agent Action | Advance to the availability request. |
| Caller | Great. Can you check Friday morning? |
| Companion | Shows the completed availability lookup: Friday 9:30 a.m. is available. No appointment has changed. |
| Agent Action | Inspect the lookup in **Tool history**, then advance to the offer. |
| Agent | Friday at 9:30 a.m. is available. Would you like me to move the consultation to that time? |
| Agent Action | Advance to Riley's decision. |
| Caller | Yes, please move it to Friday at 9:30. |
| Companion | Presents the agreed consultation change for confirmation. |
| Agent Action | Review the pending change. Advance to replay confirmation and the result. |
| Companion | Shows the successful move to Friday 9:30 a.m.; other appointments remain unchanged. |
| Agent | Your benefits consultation is now Friday at 9:30 a.m. Your other appointments are unchanged. |
| Agent Action | Inspect the completed result, then advance to the closing question. |
| Agent | Is there anything else I can help you with today? |
| Agent Action | The Replay opens **Summary**. Show the empty state, then advance to Riley's reply. |
| Caller | No, that is everything. Thank you. |
| Agent Action | The Replay selects **Create summary** during Riley's closing turn. Review the result after it appears. |
| Companion | Summarizes the request, policy review, agreed time and successful outcome, including the preparation answer and that no further questions remain. |
