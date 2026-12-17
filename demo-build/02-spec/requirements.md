# Agent Assist Demo Requirements for: [Customer Name]

## Demo Scenario and Context

[In one paragraph, describe who needs help, what they are trying to do, how the
human agent joins the conversation, and the outcome the demo should reach.]

## Customer Requirements

Name the actual questions, knowledge sources, process, workflow, tools and outcome
for this customer. Reference intake material. Extend the standing requirements
only where the customer adds a distinct behavior; preserve existing Ref numbers
and give new requirements unused numbers.

| Ref | Title | EARS requirement | Acceptance conditions | Source |
|---|---|---|---|---|
| [Ref] | [Behavior] | WHEN [situation], Agent Assist SHALL [response]. | [Observable outcome.] | [Intake document and section.] |

## Standing Requirements

Build `presenter.md` from the applicable standing and customer requirements,
using supported platform behavior. Review the script for requirement coverage
before implementation.

These requirements apply to both live and Replay demos. Ground each beat in the
platform's supported behavior before writing dialogue. Record the supporting
platform reference or verified behavior in `design.md`, alongside the selected
knowledge sources and tools. Replay must preserve those interaction rules.

| Ref | Title | EARS requirement | Acceptance conditions |
|---|---|---|---|
| 17 | Knowledge answer | WHEN the customer asks a knowledge question, Agent Assist SHALL show the human agent a relevant answer with its knowledge source. | The answer agrees with the source. The agent can open the supporting content and explain the answer in plain language. Unsupported information is identified rather than invented. |
| 18 | Process guidance | WHEN the customer asks about a process, Agent Assist SHALL help the human agent explain its requirements and next steps. | Guidance agrees with the supporting material and names relevant prerequisites, conditions and customer actions. The story includes a clarification or hesitation that the agent resolves using this guidance. |
| 19 | Tool use | WHEN assistance requires a connected-system lookup or action, Agent Assist SHALL show its purpose and outcome to the human agent. | The result answers the immediate need. Pending, failed and successful outcomes are distinguishable. The agent uses the returned result before claiming success. |
| 20 | Step-by-step workflow | WHEN the human agent begins a supported procedure, Agent Assist SHALL show the workflow with its active step and relevant guidance. | The agent can see their position, completed steps and next action together. Guidance belongs to the active step. Missing information or a blocked action prevents completion. |
| 21 | Reactive Companion | WHEN the human agent asks Companion a question, Companion SHALL answer using relevant conversation context and supporting information. | The agent asks and reviews the response before using it with the customer. Sources are accessible where needed; missing or ambiguous information is acknowledged. |
| 22 | Context continuity | WHEN relevant customer or conversation context is available, Agent Assist SHALL use it to help the human agent continue the conversation. | The agent can distinguish known information, completed actions and unresolved needs without unnecessary repeat collection. A transfer includes its reason and available handoff context. Later assistance reflects newly established facts. |
| 23 | Controlled system changes | WHEN assistance proposes a consequential system change, Agent Assist SHALL make the intended change clear and respect the required agreement and authorization before execution. | The agent can explain what will change. Required customer agreement and agent confirmation occur before execution; completion follows a successful result. Approval represents an actual action and supported control, not permission to read knowledge or perform a routine lookup. |
| 24 | Closing and summary | WHEN the conversation reaches its outcome, Agent Assist SHALL provide a summary for the human agent to review through the supported summary flow. | The agent recaps the outcome and checks for any remaining need. The summary follows its actual request or conversation-end trigger, reflects completed actions and outstanding follow-up, and does not imply a separate record was saved. |
| 25 | Clear assistance focus | WHILE the conversation progresses, Agent Assist SHALL make the current task and relevant assistance easy for the human agent to identify. | Current guidance is distinguishable from earlier suggestions. Workflow guidance appears in the context of its active step. Supporting detail and reactive assistance remain accessible. A conversational turn does not require a new card when the task has not changed. |
| 26 | Credible behavior and sequence | WHEN the demo presents an Agent Assist capability, it SHALL follow the supported interaction and information sequence for that capability. | Proactive guidance follows relevant context; reactive answers follow an agent question; tool outcomes follow execution; summaries follow their supported trigger. The story introduces no invented approval, system update or platform capability. Unverified behavior remains an open question until grounded. |
