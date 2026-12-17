# Build the customer demo

One repository clone contains one customer build. Configure its three areas:

| Folder | What belongs here |
|---|---|
| [front-end/](front-end/README.md) | Branding, caller scenarios and cockpit content. |
| [live-companion/](live-companion/README.md) | Companion instructions, guidance, knowledge, tools and delivery. |
| [companion-replay/](companion-replay/README.md) | Authored stories, timing, interactions and recordings. |

Implement the reviewed [presenter script](../02-spec/presenter.md) using its
[requirements and design](../02-spec/README.md). The scaffold is
ready to edit; replace placeholders and empty tool data with the approved
customer content. Shared application code stays in root `frontend/` and
`middleware/`. See [build loading and local commands](../../docs/guides/demo-build.md).
