# Move this repo's checks to the work system's verification shape

This repo's Makefile is already the short mini CLI, and its browser acceptance suites are
gone. What remains is kept output: evidence folders of screenshots and JSON, committed
Playwright results, and instructions and docs written around evidence snapshots. The work
system checks work with Verified lines, `verify/` scripts and findings. This entry is the
move from one to the other.

## Where the work system is

The work system checks work this way. The source is
`/Users/loso-mac/devdrive/Projects/tooling/loso-builds/work-system/standards/verification.md`.

- **A Verified line on the requirement row.** It names how the claim was checked (a
  test, a `verify/` script, a `cxas` command, or the steps a person followed), the
  result, and a pointer to the real record when one exists: a Cloud Run revision, a CES
  conversation ID, an eval run ID.
- **Two kinds of check.** The standing suite needs nothing running (unit and contract
  tests, types, lint, the style scan); `make check` runs the lanes a change touches, at a
  clean stopping point, and `make ci` adds the locked install and the build. A check that
  needs something running (an app, a browser, a deployed revision, a live agent,
  credentials) is one script in `verify/` at the repo root, opening with a docstring:
  Verifies, Why, Needs, Run, Pass. It runs when the rows it names are built, fixed or
  rechecked. No make target wraps it and nothing indexes it.
- **Red before green.** A test or script for new behavior or a fix is seen failing
  before the change and passing after. A check that locks behavior already working says
  so.
- **Written, never captured.** Screenshots, media, JSON dumps and saved payloads are not
  committed unless a person asks for one. Fixtures and replay recordings that tests read
  are inputs and stay.
- **Findings.** What a vendor service actually did goes in `.adlc/findings.md` as a dated
  entry: the service and version, what was seen, how to see it again. A person sorts the
  file when the project ends.
- **The Makefile is a mini CLI.** Every target is one line of help text pointing at a
  script or tool. Logic lives in `scripts/`. No target wraps a single test, a verify
  script, or a `cxas` command.
- **A CXAS agent has its own testing process.** Lint, callback and tool tests,
  simulations and goldens run as `cxas` commands, as `cxas-engineering` describes.
  None of them goes through the Makefile or into `verify/`.

Skills to read before starting: `verification-before-completion`,
`test-driven-development`, `ci-cd-and-automation`, `to-scope` (its req matrix
reference), and `browser-testing` for anything checked in a browser. The `.adlc/` layout
is in `/Users/loso-mac/devdrive/Projects/tooling/loso-builds/work-system/processes/adlc.md`.

## How to migrate

1. **Sort every check.** For each test folder, live script, make target and kept-output
   folder listed below, decide: needs nothing running (standing suite), needs something
   running (`verify/` script), a CXAS agent check (its `cxas` command), a tool (`scripts/`,
   with at most a pointer target), or kept output (read, then delete).
2. **Read kept output for conclusions, then delete it.** A requirement it verified gets a
   Verified line naming the check and the record pointer. A vendor behavior it recorded
   becomes a `.adlc/findings.md` entry. A conclusion with no current check leaves its row
   empty. Delete the folder in one commit; git keeps it.
3. **Move live runs into `verify/`.** One behavior per script, each with the docstring.
   Remove the make targets that wrapped them.
4. **Rewrite the instructions.** `AGENTS.md`, `README.md`, the docs index and
   `.adlc/README.md` describe the current shape and stop pointing at kept-output folders.
5. **Do not re-earn every mark at once.** Rerun a check when its row is next built, fixed
   or rechecked.

Done when no kept-output folders or committed media remain outside test inputs, every
check that needs something running is a `verify/` script with no make target, and the
repo's instructions describe this shape.

## What this repo carries

- **`docs/evidence/`.** About 7.8 MB: `companion-replay/` with `exec-compatibility/`,
  `expanded/`, `presentation/` and viewport folders (`1440x900/`, `1280x800/`), its
  `README.md`, and `uim-default-2026-09-14/` (`timeout.json`, `timeout-aria.txt`). Read
  them for conclusions still owed: a Replay or UIM result becomes a Verified line on its
  row in `.adlc/deliverable/requirements.md`, and a Google UI Modules behavior becomes a
  `.adlc/findings.md` entry. Then delete the folder.
- **`demo-build/demo-example/04-review/evidence/`.** Four screenshots and `rehearsal.json`.
  The rehearsal becomes the steps a person followed, on the row it settled; delete the rest.
- **`frontend/test-results/`.** A committed Playwright results folder (`.last-run.json`, two
  screenshots, `presentation-evidence.json`). Run output: delete it and git-ignore the
  folder.
- **`middleware/replay/recording-shapes/`.** The admission catalog is Replay's product input
  and stays. Its `evidence/contracts/` files and `declined-card.json` are what admission
  reads, so they stay as inputs; rename the folder when convenient so it reads as inputs,
  and update `AGENTS.md`'s "pinned evidence snapshots must remain byte-identical" to say
  pinned recordings and contracts. `CAPABILITY-EVIDENCE.md` is a research inventory with
  source pins: the Google behavior it establishes belongs in `.adlc/findings.md`, and the
  pins in `source-index.json`.
- **The `Makefile`.** Already in shape. `headless` and `headless-offline` drive a scenario
  and report what Companion sent: tools, and they stay as pointer targets. A Replay or
  Companion behavior that must stay true becomes a `verify/` script that uses the same
  driver.
- **`.adlc/deliverable/testing.md`.** Its "Testing removal" section lists what was removed,
  with dates and commits. Git keeps that; the file describes how each surface is checked
  today, with the standing suite and any `verify/` scripts per surface.
- **Instructions and docs.** `AGENTS.md` (the snapshot line, and "requires separate live
  evidence"), `docs/README.md` (the "supporting evidence" column, the Replay evidence link,
  and "Evidence snapshots remain exact") and the `docs/history/` folder describe the current
  shape after the move; history stays in git.
