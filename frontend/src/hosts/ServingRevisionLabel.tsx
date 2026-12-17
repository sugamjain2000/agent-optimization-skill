// Server-reported serving revision for host headers. The label reflects the
// gateway that served the page — never a browser build constant — so a stale
// tab is visibly stale. Unobtrusive muted text; absent while loading or when
// an older gateway omits the field.
import { useEffect, useState } from "react";

import { fetchHealth } from "../api/health";

export function ServingRevisionLabel() {
  const [revision, setRevision] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    fetchHealth()
      .then((health) => {
        if (!cancelled) setRevision(health.revision ?? null);
      })
      .catch(() => {
        if (!cancelled) setRevision(null);
      });
    return () => {
      cancelled = true;
    };
  }, []);

  if (!revision) return null;
  return (
    <span
      className="text-overline text-muted-foreground"
      title={`Serving revision ${revision}`}
    >
      {revision === "local" ? "Local build" : `Rev ${revision}`}
    </span>
  );
}
