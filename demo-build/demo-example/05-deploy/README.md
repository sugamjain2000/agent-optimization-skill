# Launch the worked example

The benefits consultation Replay runs locally in Custom UI or Google UI modules.
Use the [presenter script](../02-spec/presenter.md) and
[review result](../04-review/replay.md) from the same commit as the build.

From the repository root:

```sh
make sync
make replay-validate BUILD_DIR=demo-build/demo-example/03-build
make replay-build BUILD_DIR=demo-build/demo-example/03-build
make replay-library-dev BUILD_DIR=demo-build/demo-example/03-build
```

Open `http://127.0.0.1:8182/replay.html`. The default selection is **Benefits
consultation change**, UUID `30380264-3005-4c2e-8d6d-082e4c145bd7`.
Google UI modules need access to Google's CDN. No live provider configuration
is required for Replay. Keep the service terminal running; use **Restart** in
Replay options to return to the opening.

After editing Replay inputs, stop and restart the service. Rebuild the frontend
after editing its code or embedded configuration. To return to a previous
reviewed version, use that commit in a separate checkout and repeat the commands.

This example has no hosted deployment or live provider acceptance. Follow the
[customer launch guide](../../05-deploy/README.md) for those boundaries; record an
adapted demo's actual release and launch details in its working `05-deploy/` folder.
