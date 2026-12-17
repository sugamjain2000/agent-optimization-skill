# What the Companion can look up

Knowledge holds the actual FAQ answers, policies and procedures an agent can
cite. Guidance chooses when to offer help; these articles supply the content.

Start from [the article template](article-template.md). Keep this scaffold ready
for customer content; the populated fictional article is in the
[demo example](../../../../demo-example/03-build/live-companion/configure/knowledge/README.md).
Supplied originals stay in
[01-intake](../../../../01-intake).

Give each article a clear title, the question it answers, concrete steps or
facts, and relevant limits. Use the demo's approved facts and source material.
Keep final authored articles in `articles/`; do not upload the template or this
README as knowledge.

For live use, import the selected articles into the chosen knowledge resource
and bind it to the Companion using the installed `aa-engineering`
skill (`capabilities/`, `references/resource-contracts.md`). Read the actual imported content and binding back during push review.
The [saved grounding reference](../../../../../docs/reference/google-ui-modules/knowledge-and-grounding.md)
explains the supported source/citation shapes. Merely adding a file here or
mentioning its title in guidance does not make it available to the live model.
