# Cockpit presentation requirements

One document for Console, EXEC and Optum. All requirements below are approved.
Approval records the agreed design, not implementation completion. We resolve
changes in chat and update these rows, keeping IDs stable.

September 10, 2026: Bobby approved shared live/Replay presentation and an
Optum-inspired polish pass for Console. Optum's right-panel redesign and
conversation replay against a real backend remain separate work.

## Whole cockpit

| ID | Requirement | Status |
|---|---|---|
| SHELL-01 | Arrange customer context on the left, the human conversation in the middle, and guidance/Companion on the right. | Approved |
| SHELL-02 | Start with column widths of 20% / 40% / 40%. | Approved |
| SHELL-03 | Use the shared GECX theme: light by default, with light/dark/system selection; panel surfaces on a muted canvas, thin borders, subtle shadows, consistent panel headers and compact spacing. | Approved |
| SHELL-04 | Scroll each panel independently without moving the other panels. | Approved |
| SHELL-05 | Keep content and controls reachable at 1280×800 and 1440×900 without horizontal page scrolling. | Approved |
| SHELL-06 | Live and Replay use the same visible cockpit components, including controls, transcript, composers and React Companion layout. Replay supplies recorded state and drives interactions; it does not substitute a different design. | Approved |
| SHELL-07 | Keep demo disclaimers, synthetic-data explanations, raw call identifiers, event counts and wire diagnostics out of the cockpit. Hide unconfigured content instead of adding explanatory filler. | Approved |

## Left side — layout

| ID | Requirement | Status |
|---|---|---|
| LEFT-01 | Stack three areas: compact Screen pop at the top, optional CRM view below it, and call controls at the bottom. Fit profile and controls to their content; let CRM use the remaining space. | Approved |
| LEFT-02 | The Screen pop contains exactly name, phone, email and ID. Use compact label/value fields, with two columns where they fit and a full-width email row. Values remain readable at the supported viewport sizes. | Approved |
| LEFT-03 | Keep call controls reachable while reviewing profile and CRM content. | Approved |
| LEFT-04 | Keep profile and CRM content tied to the current customer; clear the previous customer's context when a different interaction begins. | Approved |
| LEFT-05 | Provide three independently optional CRM areas: Accounts / products, Recent interactions and Open cases. | Approved |
| LEFT-07 | Show the customer profile and any configured CRM content when the interaction starts. | Approved |
| LEFT-08 | Fill missing profile fields from the single built-in fallback defined below; reuse these fixed values. | Approved |

### Screen pop — customer profile

| ID | Field | Requirement | Status |
|---|---|---|---|
| POP-01 | Name | Include the customer's name. Fallback: Bobby Losoya. | Approved |
| POP-08 | Phone | Include the customer's phone number. Fallback: 7735900084. | Approved |
| POP-09 | Email | Include the customer's email address. Fallback: losoyab@google.com. | Approved |
| POP-02 | ID | Include the customer's identifier. Fallback: DEMO-001. | Approved |

### CRM view

| ID | Area | Fields | Status |
|---|---|---|---|
| CRM-01 | Accounts / products — optional | Product or plan, identifier, status, optional balance or coverage. | Approved |
| CRM-02 | Recent interactions — optional | Date, channel, reason and outcome. | Approved |
| CRM-03 | Open cases — optional | Reference, subject, status, optional owner or last update. | Approved |
| CRM-05 | Unconfigured areas | Hide unconfigured CRM areas to keep the view compact. | Approved |
| CRM-06 | Records and updates | Show supplied records as simple rows without nested cards, scroll within the CRM area, and update when its source data changes. | Approved |

### Call controls

Approved core call controls.

| ID | Control / display | Scope | Requirement | Status |
|---|---|---|---|---|
| CALL-20 | Start / Accept interaction | Core live | Start a new interaction or accept the current offer, as appropriate to the host's mode. | Approved |
| CALL-06 | End conversation | Core live | Ask for confirmation before ending the interaction for both participants; Cancel keeps it running. | Approved |
| CALL-05 | Mute / Unmute | Core voice only | Toggle the agent microphone while preserving received caller audio. | Approved |
| CALL-01 | Status, channel and duration | Core live | Show one compact line above the buttons: interaction state, Voice/Text, and elapsed time, e.g. Connected · Voice · 03:42. | Approved |
| CALL-08 | Audio recovery | Core voice only | Show Enable audio only when playback is blocked, and Reconnect audio only when manual recovery is needed; both act on the same call. | Approved |
| CALL-11 | Pending / error feedback | Core actions | Show pending action state, prevent duplicate submission, and display action failures. | Approved |
| CALL-21 | Control presentation | All modes | Use a consistent panel header, full-width call buttons and a soft red End conversation button; separate playback controls with a divider. | Approved |

## Middle — human conversation

| ID | Requirement | Status |
|---|---|---|
| MID-01 | Show messages in conversation order with clear speaker labels: the cockpit operator / human agent has chat bubbles on the right; the customer has chat bubbles on the left. | Approved |
| MID-02 | Keep the human conversation visible while using guidance, Companion chat or summary. | Approved |
| MID-03 | Follow new messages automatically; pause following when the user scrolls back and provide a Jump to latest control. | Approved |
| MID-04 | Keep text input at the bottom for live text; hide it for voice and make Replay non-editable. | Approved |
| MID-05 | When captured pre-handoff customer context exists, show it in a collapsible section above the transcript, distinct from the Replay continuation. | Approved |
| MID-06 | Show a speaker label and available timestamp with each message in both live and Replay. Keep bubble padding and message spacing consistent across modes. | Approved |
| MID-07 | Provide Copy for both speakers' messages, including in Replay, with copied feedback. Human transcript messages have no Edit or Regenerate actions. | Approved |

## Right side — guidance and Companion

| ID | Requirement | Status |
|---|---|---|
| RIGHT-01 | Show current guidance by default. | Approved |
| RIGHT-02 | Keep earlier guidance accessible. | Approved |
| RIGHT-03 | Place proactive guidance above the reactive Companion workspace. | Approved |
| RIGHT-04 | Provide Earlier / Newer guidance navigation, distinguish current from earlier guidance, and provide Return to current. | Approved |
| RIGHT-05 | Preserve the user's history-browsing position when new guidance arrives; show Return to current rather than switching their view automatically. | Approved |
| RIGHT-06 | Preserve the Companion conversation while reviewing guidance history. | Approved |
| RIGHT-07 | Show sources with the guidance or answer they support. | Approved |
| RIGHT-08 | Provide Assistant, Summary and Tool history tabs in the lower workspace. | Approved |
| CALL-07 | Keep summary generation under Summary in the right-hand reactive Companion workspace; do not include Wrap up / Generate summary in call controls. | Approved |
| RIGHT-09 | Provide a resizable divider between the upper guidance region and lower Companion workspace. | Approved |
| RIGHT-10 | Clearly distinguish pending, completed and failed tool actions. | Approved |
| RIGHT-11 | Show empty, loading and failure states within the affected region. | Approved |
| RIGHT-12 | In Custom UI, show workflow progress alongside current guidance. Google UI modules use their native workflow placement. Do not display a raw blackboard variables panel. | Approved |

## Mode differences

| ID | Requirement | Status |
|---|---|---|
| VAR-01 | Customer branding and populated CRM areas may vary within this contract; call controls follow the agreed host/mode scope. | Approved |
| VAR-02 | Replay call buttons stay visible and disabled; show call facts for the selected recording position or identify missing facts as not recorded. Use a roomier call-controls panel with full-width call buttons, then a divider and Replay playback section containing navigation and options. No Replay pill. Keep the story description in options; playback remains local and never operates a live call. | Approved |
| VAR-03 | Replay history contains only guidance available at the selected playback position; rewinding never exposes future guidance. | Approved |
| VAR-04 | Keep the same cockpit shell for React and Google modules. Google is the Console build default and uses its native assistance layout, tabs and controls; React remains selectable. In live and Replay, Google owns the entire right panel: no custom React headers, workflow strips, supplements or summary cards around it. Only host loading/error/retry UI may surround it. | Approved |
| VAR-05 | Preserve existing host capabilities, including Optum voice and suggestion feedback, when changing presentation. | Approved |
| VAR-06 | Playback clicks and cues reveal recorded events, show drafts and operate the shared tabs, disclosures, scrolling and local approvals. Pause, stepping and rewind preserve recorded order and never invoke live services. Disabling live actions does not hide Copy or inspection controls. | Approved |
