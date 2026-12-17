# Live Companion build

This is the reusable customer build scaffold. Its templates, neutral tools app
and push scripts stay here when the repository is cloned. Replace placeholders
and add customer content using the approved requirements. The populated
[demo example](../../demo-example/03-build/live-companion/README.md) is a reference.

Implement the reviewed [presenter script](../../02-spec/presenter.md) from the
demo's [requirements and design](../../02-spec/README.md), then:

1. [Configure](configure): author a version and the guidance, tools, knowledge
   and environment bindings it needs.
2. [Push](push): create or update the required cloud resources and verify their
   configuration by reading it back.

The [version index](configure/versions) identifies the current candidate.
Behavioral rehearsal belongs in [04-review](../../04-review); final publishing
and launch instructions belong in [05-deploy](../../05-deploy).

Build references: [live package contract](../../../docs/guides/demo-build.md),
[live setup and acceptance](../../../docs/live-loopback-acceptance.md), and
[Companion source map](../../../docs/README.md). Select optional patterns from
[reusable assets](../../reusable-assets/README.md) when they fit the demo requirements.
