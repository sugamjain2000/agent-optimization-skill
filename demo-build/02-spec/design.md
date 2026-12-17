# Agent Assist Demo Design for: [Customer Name]

Complete this after reviewing [customer and standing requirements](requirements.md).
Use it to establish what the platform can support before drafting
[presenter.md](presenter.md). Include only capabilities the customer needs.

## Demo setup

- Mode: [Live Companion / Companion Replay / both; identify which portions.]
- Renderer: [Custom React / Google UI modules / both.]
- Opening context: [What the human agent already knows, where it comes from,
  and what remains unresolved. Identify captured versus prepared context.]
- Intended outcome: [What the customer and human agent accomplish.]

## Requirement to demonstration

Add one row per distinct behavior or related group of requirements. Link the
specific platform contract or verified behavior that supports it in the chosen
mode and renderer. Start with the [platform source map](../../docs/README.md).
For multiple replays, give each a distinct folder and display name. After
drafting the presenter script, link its named section to that folder in the
Build location column. Requirement refs may be shared across replays.

| Requirement refs | Customer need and assistance | Content source or tool | Supported behavior and reference | Presenter moment | Build location |
|---|---|---|---|---|---|
| [Refs] | [What the agent needs and what appears.] | [Knowledge article, system response, or declared synthetic data.] | [Link; state any limitation.] | [Section or moment; fill after drafting.] | [File or configuration to implement.] |

For the capabilities used, make the relevant details explicit in those rows:

- Knowledge: the source, useful excerpt, and how the agent opens it.
- Process or workflow: prerequisites, active-step guidance and progression.
- Tools: lookup or change, required agreement/authorization, and visible result.
- Reactive Companion: the agent's question and the context/source for its answer.
- Summary: the supported trigger, content and where the agent reviews it.

A prepared Replay result still follows the supported interaction sequence.
Record any unverified behavior below before writing it as a working interaction.
Do not add a workflow, tool or approval solely to fill this template.

## Open questions

[Only unresolved customer or platform decisions that affect this design.
Identify what evidence or answer is needed; remove this section when settled.]
