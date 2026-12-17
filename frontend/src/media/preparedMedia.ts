import type { MediaRole } from "./protocol";
import type { VoiceResourcePort } from "./VoiceMediaResources";

const prepared = new Map<string, VoiceResourcePort>();

function key(callId: string, role: MediaRole): string {
  return `${callId}:${role}`;
}

export async function retainPreparedVoiceMedia(
  callId: string,
  role: MediaRole,
  resources: VoiceResourcePort,
): Promise<void> {
  const mediaKey = key(callId, role);
  const previous = prepared.get(mediaKey);
  if (previous && previous !== resources) await previous.close();
  prepared.set(mediaKey, resources);
}

export function takePreparedVoiceMedia(
  callId: string,
  role: MediaRole,
): VoiceResourcePort | null {
  const mediaKey = key(callId, role);
  const resources = prepared.get(mediaKey) ?? null;
  prepared.delete(mediaKey);
  return resources;
}

export async function disposePreparedVoiceMedia(
  callId: string,
  role: MediaRole,
): Promise<void> {
  const resources = takePreparedVoiceMedia(callId, role);
  await resources?.close();
}
