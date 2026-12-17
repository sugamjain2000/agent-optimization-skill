# Reusable assets

Optional ingredients to select and adapt for a demo. Build scaffolding and
working scripts stay in `demo-build/03-build/`; populated scenario content
stays in `demo-build/demo-example/`.

| Folder | What to keep here | Where selected content goes |
|---|---|---|
| [instructions/](instructions) | Useful overarching instruction snippets. | The configured version's `overarchingGuidance`. |
| [guidance/](guidance) | Reusable conditions and guidance actions. | The build's guidance files and selected version's `guidanceInstructions`. |
| [tools/](tools) | Common tool schemas and integration patterns. | The build's `configure/tools-app/`, aligned with implemented endpoints. |

These collections start empty. Add a pattern when content review identifies
something worth reusing. Keep its purpose, applicable conditions and required
dependencies beside it. Selecting an asset does not add a standing requirement;
the demo's requirements determine what to build.

The older healthcare patterns remain scoped to the example pending review.
Do not treat them as defaults for new demos.
