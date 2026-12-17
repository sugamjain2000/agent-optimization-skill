# Companion design library

Retool the repository so a Companion demo is built to requirements and the
golden conversation is written from the run, the way `cx-agent-demo-console`
builds a virtual agent. The CX library's rules, templates, interview, and
simulation loop are ported for Companions; demo content moves into packages
under `packages/`; the first package is **Cymbal Health**, a health plan
member-services line generalised from the Optum pilot's twelve user stories,
so the guidance reads as grounded healthcare help rather than a script. The
guided click-through replays a recorded golden run and carries a Live toggle.
The hand-written payload packs, the director bar, the delivery-support YAML,
the Optum-named tool app, and the vendored pilot source leave the tree.

The [specification](../spec/companion-design-library.md) names the package
format, the loaders, the strip list, and what it means for the Optum pilot to
become a downstream consumer of this repository.
