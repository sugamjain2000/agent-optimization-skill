# Front-end demo content

Edit these files to configure what the console displays. Application components
and styling remain in the repository's root `frontend/` directory.

| File | Content |
|---|---|
| `demo.toml` | Demo identity, persona and Assist view; optional `golden` recording filename. |
| `brand.json` | Customer display name, short name and footer copy. |
| `customer-card.json` | Cockpit customer fields and activity. |
| `callers.json` | Caller personas, scenario openings and private briefing details. |
| `example-prompts.json` | Three short suggested Companion questions. |

For the live and guided console, fill these files from the design. Standalone
Replay gets each replay's name and opening customer context from its own
`manifest.json`; `demo.toml` still selects the Assist view for the frontend build.
Keep those contexts consistent where the design calls for the same scenario.

The backend validates these files and serves their public descriptor at
`GET /api/v1/demo`. Provider settings and credentials do not belong here.
The optional guided recording lives in `../companion-replay/recordings/`;
`golden` selects its filename. Without one, the guided view explains that no
recording has been configured. Use the Replay story player for authored stories.

Choose the assistance panel in `demo.toml`:

```toml
[assist_view]
default = "custom" # or "google-ui-modules"
allow_switch = true
```

This controls the default for live views and Replay. `allow_switch = false` hides
the **Assist view** selector and fixes the configured choice. Custom UI and Google
UI modules share the same customer content and conversation or recording.
The frontend bundles these settings; rebuild after editing a deployed demo.
Google UI modules need access to Google's CDN.
