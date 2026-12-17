// The director bar's recording stepper: loads the selected package's
// golden recording (the same one the guided click-through replays) and
// steps through its checkpoints, in place of the ad hoc buttons — a
// director can compare a scripted recording against live improvised
// injection without leaving `/demo.html` (companion-design-library L6).
import { validateRecording } from "@gecx/companion-kit/replay";
import { useCallback, useState } from "react";
import { useDemo } from "@/api/useDemo";
import { compileRecording, type GuidedDemoScript } from "../recordingScript";
import { useGuidedDemo } from "../../hosts/guided/useGuidedDemo";

export function useDirectorRecording() {
  const { package: loadedPackage } = useDemo();
  const [script, setScript] = useState<GuidedDemoScript | null>(null);
  const playback = useGuidedDemo(script);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(() => {
    if (!loadedPackage?.golden) {
      setError("No guided recording is configured for this demo.");
      return;
    }
    setLoading(true);
    setError(null);
    const url = `/demo-recordings/${loadedPackage.golden}`;
    fetch(url)
      .then(response => {
        if (!response.ok) throw new Error(`Recording fetch failed: GET ${url} (${response.status}).`);
        return response.json() as Promise<unknown>;
      })
      .then(payload => {
        setScript(compileRecording(validateRecording(payload)));
        setLoading(false);
      })
      .catch((fetchError: unknown) => {
        setError(fetchError instanceof Error ? fetchError.message : "Failed to load the recording.");
        setScript(null);
        setLoading(false);
      });
  }, [loadedPackage]);

  const unload = useCallback(() => {
    setScript(null);
    setError(null);
  }, []);


  return {
    available: script !== null,
    loading,
    error,
    index: playback.index,
    total: script?.checkpoints.length ?? 0,
    replay: script ? playback : null,
    package: loadedPackage,
    load,
    unload,
    back: playback.back,
    advance: playback.advance,
  };
}
