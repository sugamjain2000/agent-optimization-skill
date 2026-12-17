// Loads the guided click-through's script: the current build's public
// descriptor names the recording (`golden`), then this fetches
// `/demo-recordings/<filename>` — served as a static asset — validates it, and
// compiles it into the checkpoint-sliced script `useGuidedDemo` replays
// (companion-design-library L6).
import { useEffect, useState } from "react";

import { validateRecording } from "@gecx/companion-kit/replay";

import { useDemo } from "@/api/useDemo";

import { compileRecording, type GuidedDemoScript } from "../../demo-mode/recordingScript";

interface UseRecordingScriptResult {
  package: ReturnType<typeof useDemo>["package"];
  script: GuidedDemoScript | null;
  loading: boolean;
  error: string | null;
}

export function useRecordingScript(): UseRecordingScriptResult {
  const { package: loadedPackage, loading: packageLoading, error: packageError } = useDemo();
  const [recordingState, setRecordingState] = useState<{ script: GuidedDemoScript | null; error: string | null }>({
    script: null,
    error: null,
  });

  useEffect(() => {
    if (!loadedPackage?.golden) return;
    let cancelled = false;
    const url = `/demo-recordings/${loadedPackage.golden}`;
    fetch(url)
      .then(response => {
        if (!response.ok) throw new Error(`Recording fetch failed: GET ${url} (${response.status}).`);
        return response.json() as Promise<unknown>;
      })
      .then(payload => {
        if (cancelled) return;
        const script = compileRecording(validateRecording(payload));
        setRecordingState({ script, error: null });
      })
      .catch((error: unknown) => {
        if (cancelled) return;
        setRecordingState({ script: null, error: error instanceof Error ? error.message : "Failed to load the recording." });
      });
    return () => {
      cancelled = true;
    };
  }, [loadedPackage]);

  if (packageError) return { package: loadedPackage, script: null, loading: false, error: packageError };
  if (packageLoading || !loadedPackage) return { package: loadedPackage, script: null, loading: true, error: null };
  if (!loadedPackage.golden) return { package: loadedPackage, script: null, loading: false, error: "No guided recording configured. Add a recording in companion-replay/recordings and select it in front-end/demo.toml." };
  if (!recordingState.script && !recordingState.error) return { package: loadedPackage, script: null, loading: true, error: null };
  return { package: loadedPackage, script: recordingState.script, loading: false, error: recordingState.error };
}
