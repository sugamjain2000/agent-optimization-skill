# What the Companion should suggest

Guidance describes when assistance should appear and what it should tell the
human agent to do. Start from [guidance-template.yaml](guidance-template.yaml)
and replace its placeholders using the approved demo requirements.

Assemble selected entries into the version YAML's `guidanceInstructions`.
Only that version YAML is pushed; this folder is not automatically merged.
Keep facts in the knowledge or tool source so guidance does not become another
copy of the answer.

See the example's [configured version](../../../../demo-example/03-build/live-companion/configure/versions/companion-agent-v1.yaml)
for complete guidance entries. Select only those needed by the demo requirements.
