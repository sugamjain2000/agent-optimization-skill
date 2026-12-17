import type { ComponentProps } from "react";

import { cn } from "@/baseline/lib/utils";

/** Shared form field; semantic surface, focus, and disabled treatment.
 * `appearance="embedded"` is the unstyled variant for fields that live
 * inside an already-bordered container (e.g. the composer pill). */
export function Input({ className, appearance = "field", ...props }: ComponentProps<"input"> & { appearance?: "field" | "embedded" | undefined }) {
  return <input className={cn("h-10 w-full px-3 text-sm outline-none disabled:cursor-not-allowed disabled:opacity-50",
    appearance === "embedded" ? "rounded-full border-0 bg-transparent" : "rounded-md border border-input bg-card focus-visible:ring-2 focus-visible:ring-offset-2 focus-visible:ring-offset-background focus-visible:ring-ring",
    className)} {...props} />;
}
