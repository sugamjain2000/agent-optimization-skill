# Cue bundles — deterministic storyboards for the live leg

One `*.yaml` file per storyboard. When `[cues] library` in
`console.config.toml` names this directory, the gateway loads every bundle
here at startup — the same way `[replay] library` loads its packs. The
footer watermark activates the service at runtime and switches between the
bundles found here.

Start from [_bundle-template.yaml](_bundle-template.yaml) and replace its
placeholders — files starting with `_` are skipped by the loader, so rename
your copy without the underscore. Authoring rules — single-word anchors,
`after_rule_id` progression, emit payloads — are in the service's own guide:
`middleware/gateway/src/companion_gateway/cues/README.md`.

A bundle is self-describing: `bundle_id`, `display_name`, `description` and
`rules`. There is no index file. `default_bundle` in `[cues]` picks which one
is active at boot; otherwise the first loaded bundle is active.

Files here are local fixtures consumed by the gateway at startup. Nothing
under this directory is pushed to a provider.
