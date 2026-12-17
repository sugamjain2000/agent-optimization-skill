# Launch the reviewed demo

Fill in this page for the reviewed customer build. It is the launch handoff;
the presenter script stays in [02-spec/presenter.md](../02-spec/presenter.md).
Link the script rather than maintaining a second copy in a deliverables folder.

## Launch details

- Reviewed commit: [Commit used to build; identify uncommitted changes.]
- Mode and renderer: [Replay, live, or both; selected UI.]
- Build directory: [Normally `demo-build/03-build`.]
- Target and entrypoint: [Local URL or deployed URL.]
- Review result: [Link to the completed review in `04-review/`.]
- Restart or rollback: [Exact command or previously reviewed deployed revision.]

## Local Replay delivery

From the repository root, install dependencies, validate the selected build and
build its frontend:

```sh
make sync
make replay-validate
make replay-build
make replay-library-dev
```

Open `http://127.0.0.1:8182/replay.html`. The service serves both Replay APIs and
`frontend/dist-replay/`. Keep this terminal running during the demonstration.
Use the same `BUILD_DIR` on all build/launch commands when selecting another build.
Google UI modules require CDN access even though Replay needs no live provider.

After edits, stop the service and restart it to recompile Replay data. Rebuild
the frontend after changes to its code or embedded Assist view settings. For
rollback, run the last reviewed commit from a separate checkout and repeat the
build/launch steps; preserve the current working changes.

## Live console delivery

Configure and read back the required cloud resources using
[03-build/live-companion](../03-build/live-companion/README.md), then complete a
live rehearsal. For local use, launch `make dev-backend` and `make dev-frontend`
in separate terminals with the same `BUILD_DIR`; open
`http://127.0.0.1:5173/demo.html`. Runtime settings come from `CONSOLE_CONFIG`.
The development frontend proxies API requests to the local backend.

A successful cloud configuration push does not publish the console application.

## Hosted delivery

The root Dockerfile packages the selected build, frontend, gateway and Replay into
one service. `cloudbuild.yaml` builds and tests that image; `make deploy` updates
an existing Cloud Run service from a clean commit. The default template target,
access policy and launch commands are in [Cloud Run deployment](../../docs/guides/deployment.md).
Customer builds supply their own target, origin, provider configuration and
admission. Keep private environment files and credentials outside Git.

## Launch smoke result

[Record the target, date and result. Open the selected demo in the intended
renderer, verify the opening, complete one representative assistance/action,
and check reset. For live delivery, verify an actual provider response.
Identify anything that failed or was not exercised.]
