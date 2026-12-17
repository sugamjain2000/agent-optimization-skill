# Shape reference (machine-derived)

Every class below was parsed directly out of `v1companion.js` by reading each
class's own `prototype.l()` declaration, which carries the authoritative field
list plus the repeated (`L`) and message (`A`) type maps. Anything in `keys` but
in neither map is a scalar.

This file exists because the deserialiser copies **only** a class's declared
fields and silently drops everything else — so an extra or misspelled field is
invisible at runtime rather than an error. Where a hand-written sibling document
disagrees with this file, this file is correct.

Class identifiers are minified and change on every Google build. They are
included only as breadcrumbs for re-deriving this table, never as API.

Closure below is every class reachable from the companion suggestion root.

| Class | Field | Type |
|---|---|---|
| `CN` | `guidances` | repeated&lt;yN&gt; |
|  | `reactiveResponse` | message&lt;BN&gt; |
| `yN` | `groundingMetadata` | message&lt;zN&gt; |
|  | `instructionSource` | message&lt;AN&gt; |
|  | `knowledgeSources` | repeated&lt;lN&gt; |
|  | `suggestedAction` | scalar |
|  | `suggestedQueriesAndAnswers` | repeated&lt;mN&gt; |
|  | `suggestedReply` | scalar |
|  | `suggestedWorkflows` | repeated&lt;nN&gt; |
|  | `toolCalls` | repeated&lt;wN&gt; |
|  | `workflowState` | message&lt;xN&gt; |
| `BN` | `groundingMetadata` | message&lt;zN&gt; |
|  | `response` | scalar |
|  | `toolCalls` | repeated&lt;wN&gt; |
| `lN` | `knowledgeArticleTitle` | scalar |
|  | `knowledgeArticleUrl` | scalar |
|  | `knowledgeSnippet` | scalar |
| `mN` | `answer` | scalar |
|  | `query` | scalar |
| `nN` | `description` | scalar |
|  | `displayName` | scalar |
|  | `workflow` | scalar |
| `wN` | `toolCallInfo` | message&lt;QN&gt; |
| `zN` | `groundingChunks` | repeated&lt;YN&gt; |
|  | `groundingSupports` | repeated&lt;ZN&gt; |
|  | `searchEntryPoint` | scalar |
|  | `webSearchQueries` | scalar |
| `AN` | `actions` | repeated&lt;bO&gt; |
|  | `condition` | scalar |
|  | `displayDetails` | scalar |
|  | `displayName` | scalar |
|  | `metadata` | scalar |
|  | `triggerEvent` | scalar |
| `xN` | `error` | message&lt;qN&gt; |
|  | `executionId` | scalar |
|  | `state` | scalar |
|  | `stepVariables` | repeated&lt;uN&gt; |
|  | `steps` | repeated&lt;rN&gt; |
|  | `toolCallHistory` | repeated&lt;vN&gt; |
|  | `workflowDetails` | message&lt;nN&gt; |
| `QN` | `toolCall` | message&lt;RN&gt; |
|  | `toolCallResult` | message&lt;SN&gt; |
| `YN` | `retrievedContext` | message&lt;WN&gt; |
|  | `web` | message&lt;XN&gt; |
| `ZN` | `groundingChunkIndices` | scalar |
|  | `segment` | message&lt;aO&gt; |
| `bO` | `description` | scalar |
| `uN` | `stepId` | scalar |
|  | `variables` | repeated&lt;sN&gt; |
| `rN` | `actions` | repeated&lt;pN&gt; |
|  | `details` | message&lt;oN&gt; |
|  | `error` | message&lt;qN&gt; |
|  | `outcome` | scalar |
|  | `state` | scalar |
| `vN` | `stepId` | scalar |
|  | `toolCall` | message&lt;wN&gt; |
| `qN` | `code` | scalar |
|  | `details` | scalar |
|  | `message` | scalar |
| `RN` | `action` | scalar |
|  | `answerRecord` | scalar |
|  | `cesApp` | scalar |
|  | `cesTool` | scalar |
|  | `cesToolset` | scalar |
|  | `createTime` | scalar |
|  | `inputParameters` | scalar |
|  | `state` | scalar |
|  | `tool` | scalar |
|  | `toolDisplayDetails` | scalar |
|  | `toolDisplayName` | scalar |
|  | `triggeringInstruction` | message&lt;kM&gt; |
| `SN` | `action` | scalar |
|  | `answerRecord` | scalar |
|  | `cesApp` | scalar |
|  | `cesTool` | scalar |
|  | `cesToolset` | scalar |
|  | `content` | scalar |
|  | `createTime` | scalar |
|  | `error` | message&lt;uQ&gt; |
|  | `groundingMetadata` | message&lt;zN&gt; |
|  | `rawContent` | scalar |
|  | `tool` | scalar |
| `WN` | `text` | scalar |
|  | `title` | scalar |
|  | `uri` | scalar |
| `XN` | `domain` | scalar |
|  | `title` | scalar |
|  | `uri` | scalar |
| `aO` | `endIndex` | scalar |
|  | `startIndex` | scalar |
|  | `text` | scalar |
| `sN` | `value` | scalar |
|  | `variable` | message&lt;tN&gt; |
| `pN` | `action` | message&lt;iN&gt; |
|  | `error` | message&lt;qN&gt; |
|  | `outcome` | scalar |
|  | `state` | scalar |
| `oN` | `id` | scalar |
|  | `subtitle` | scalar |
|  | `title` | scalar |
| `kM` | `agentAction` | scalar |
|  | `condition` | scalar |
|  | `displayDetails` | scalar |
|  | `displayName` | scalar |
|  | `duplicateCheckResult` | message&lt;jM&gt; |
|  | `instructionSource` | scalar |
|  | `metadata` | scalar |
|  | `silentThinking` | scalar |
|  | `systemAction` | scalar |
|  | `toolResourceMap` | scalar |
|  | `triggeringEvent` | scalar |
| `uQ` | `message` | scalar |
|  | `retryable` | scalar |
| `tN` | `booleanType` | message&lt;wQ&gt; |
|  | `description` | scalar |
|  | `enumType` | message&lt;xQ&gt; |
|  | `name` | scalar |
|  | `numberType` | message&lt;yQ&gt; |
|  | `stringType` | message&lt;zQ&gt; |
| `iN` | `humanAgentAction` | message&lt;jN&gt; |
|  | `systemAction` | message&lt;kN&gt; |
| `jM` | `duplicateSuggestions` | repeated&lt;iM&gt; |
| `xQ` | `values` | scalar |
| `jN` | `informationCollectionAction` | message&lt;cO&gt; |
|  | `informationalResponseAction` | message&lt;fO&gt; |
|  | `manualExternalSystemAction` | message&lt;gO&gt; |
| `kN` | `cesToolSpec` | message&lt;fN&gt; |
|  | `displayDetails` | message&lt;dO&gt; |
|  | `toolsetTool` | message&lt;tQ&gt; |
| `iM` | `answerRecord` | scalar |
|  | `similarityScore` | scalar |
|  | `suggestionIndex` | scalar |
| `cO` | `displayDetails` | message&lt;dO&gt; |
|  | `messageSuggestionConfig` | message&lt;eO&gt; |
|  | `variables` | repeated&lt;tN&gt; |
| `fO` | `displayDetails` | message&lt;dO&gt; |
|  | `messageSuggestionConfig` | message&lt;eO&gt; |
| `gO` | `displayDetails` | message&lt;dO&gt; |
|  | `variables` | repeated&lt;tN&gt; |
| `fN` | `asyncExecution` | scalar |
|  | `cesTool` | scalar |
|  | `confirmationRequirement` | scalar |
|  | `proactiveEnabled` | scalar |
|  | `reactiveEnabled` | scalar |
|  | `suggestionBehavior` | scalar |
| `dO` | `content` | scalar |
|  | `enableMarkdown` | scalar |
| `tQ` | `asyncExecution` | scalar |
|  | `confirmationRequirement` | scalar |
|  | `operationId` | scalar |
|  | `proactiveEnabled` | scalar |
|  | `reactiveEnabled` | scalar |
|  | `suggestionBehavior` | scalar |
|  | `toolset` | scalar |
| `eO` | `content` | scalar |
|  | `verbatim` | scalar |
