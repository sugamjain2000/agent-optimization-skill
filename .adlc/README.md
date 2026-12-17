# Design and work state

`.adlc/` is this repository's record of what it is for, what it must do, and the work
that got it there.

```text
.adlc/
  README.md               this guide
  process-feedback.md     one dated line whenever a step of the process was confusing, wrong or missing
  findings.md             dated entries: what a vendor service actually did, and how to see it again
  roadmap/
    ROADMAP.md            index: one row per item; stage is the only status it carries
    <slug>.md             an idea: anything worth keeping
  deliverable/
    scope.md              why, who it's for, the areas in and out, environment, definition of done
    requirements.md       every requirement, by area, in the req matrix format; the only place one lives
    design.md             the system as built
    testing.md            how each surface gets checked
  fix/<slug>.md           feedback on something built: one issue or a round, each item sorted and resolved
  spec/<slug>.md          one change: its definition of done, links to the rows it delivers, design, verification
  tickets/<id>-<slug>.yaml pure-YAML slice, fix, chore, or decision ticket linked to its owning spec
  work/<slug>/BUILD.md    only when the work spans sessions: goal, finish, authority, current state
```

Create each file when the first artifact needs it. An empty folder reads as
process that is not happening.

Stage, in the roadmap index: `idea` → `designed` → `done`, or `dropped`.

Nothing here is deleted. Finished specs, fixes and builds stay as the record of what
happened. The title is how people refer to the work; its lowercase slug is the path, and
it never changes. Each file holds its own current truth, not a drafting diary.
