import type { ComponentProps } from "react";

import { cn } from "@/baseline/lib/utils";

/** Native select retains browser keyboard behavior under the shared field recipe. */
export function Select({ className, ...props }: ComponentProps<"select">) {
  return <select className={cn("h-10 rounded-md border border-input bg-card px-3 text-sm outline-none focus-visible:ring-2 focus-visible:ring-ring disabled:cursor-not-allowed disabled:opacity-50", className)} {...props} />;
}
