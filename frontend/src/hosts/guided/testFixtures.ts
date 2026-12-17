// Test-only fixture: the Cymbal Health `declined-card` recording, compiled
// the same way the guided host compiles whatever recording it fetches at
// runtime. Reads the file directly (rather than a static import) so this
// stays a Node-side test fixture and never becomes part of the app bundle.
// Resolved from the test runner's cwd (the frontend/ package root) rather
// than import.meta.url, which vitest's transform does not guarantee is a
// file: URL for every pool.
import { readFileSync } from "node:fs";
import path from "node:path";

import { validateRecording } from "@gecx/companion-kit";

import { compileRecording } from "../../demo-mode/recordingScript";

const recordingPath = path.resolve(process.cwd(), "../demo-build/demo-example/03-build/companion-replay/recordings/declined-card.json");
const recordingJson: unknown = JSON.parse(readFileSync(recordingPath, "utf8"));

export const guidedDemoScript = compileRecording(validateRecording(recordingJson));
