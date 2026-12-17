"use client";

import { useMemo, useSyncExternalStore } from "react";
import { useAuiState } from "@assistant-ui/react";
import { useShallow } from "zustand/react/shallow";

// Blob URLs belong to committed subscriptions, never speculative renders.
// The last subscriber releases the URL, including StrictMode's remount cycle.
function createFileSrcStore(file: File | undefined) {
  let url: string | undefined;
  const listeners = new Set<() => void>();
  return {
    getSnapshot: () => url,
    subscribe(onChange: () => void) {
      listeners.add(onChange);
      if (file && url === undefined) {
        url = URL.createObjectURL(file);
        for (const listener of listeners) listener();
      }
      return () => {
        listeners.delete(onChange);
        if (listeners.size === 0 && url !== undefined) {
          URL.revokeObjectURL(url);
          url = undefined;
        }
      };
    },
  };
}

const noFileSrc = () => undefined;
const useFileSrc = (file: File | undefined) => {
  const store = useMemo(() => createFileSrcStore(file), [file]);
  return useSyncExternalStore(store.subscribe, store.getSnapshot, noFileSrc);
};

export const useAttachmentSrc = () => {
  const { file, src } = useAuiState(
    useShallow((s): { file?: File; src?: string } => {
      if (s.attachment.type !== "image") return {};
      if (s.attachment.file) return { file: s.attachment.file };
      const src = s.attachment.content?.filter((c) => c.type === "image")[0]
        ?.image;
      if (!src) return {};
      return { src };
    }),
  );

  return useFileSrc(file) ?? src;
};
