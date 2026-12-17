# Repository checks and exports

These utilities maintain the application and its shared source. Start customer
demo work in [demo-build](../demo-build/README.md).

| Folder | What it does |
|---|---|
| `checks/` | Repository layout checks, Replay source/dependency checks, isolated installation checks, and local test-service launchers. |
| `distribution/` | Exports selected Companion and Replay source into downstream repositories and checks their pinned copies. Includes export templates and tests. |

Use `make help` for the checks. The [consumer guide](../docs/guides/consumers.md)
describes exports. The export tool can still read older committed source layouts.
Live Companion creation and push scripts stay with the
[live build](../demo-build/03-build/live-companion/README.md).
