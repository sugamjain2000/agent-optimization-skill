// Human-in-the-loop confirmation gate card, typed on the kit's
// ConfirmationGate (migration M2). Parameter values arrive as the
// BFF-projected parameterSummary — never raw tool arguments (G2).
import { useRef, useState } from "react";
import type { ConfirmationGate } from "@gecx/companion-kit/replay";

import { Button } from "@/baseline/components/ui/button";

import { InsetKeyValues } from "../../chrome/primitives";

export function GateCard({
  gate,
  onDecide,
  allowReject = true,
  embedded = false,
}: {
  gate: ConfirmationGate;
  embedded?: boolean | undefined;
  onDecide?: ((gateId: string, approved: boolean) => void | Promise<void>) | undefined;
  allowReject?: boolean | undefined;
}) {
  const [submitting, setSubmitting] = useState(false);
  const inFlight = useRef(false);
  const pending = gate.status === "PENDING" && !submitting;
  const decide = async (approved: boolean) => {
    if (!onDecide || !pending || inFlight.current) return;
    inFlight.current = true;
    setSubmitting(true);
    try { await onDecide(gate.gateId, approved); } catch { /* The host projects the action failure. */ }
    finally { inFlight.current = false; setSubmitting(false); }
  };
  const Container = embedded ? "section" : "article";
  return (
    <Container className={embedded ? "border-t pt-3 text-card-foreground" : "rounded-lg border border-warning/50 bg-card p-3 text-card-foreground shadow-(--elevation-raised)"}>
      <div className="flex items-baseline gap-2">
        <h3 className="text-sm font-semibold">Confirmation needed</h3>
        <span className="ml-auto rounded-full bg-warning/10 px-2 py-0.5 text-xs font-medium">
          {gate.status.toLowerCase()}
        </span>
      </div>
      <p className="mt-2 text-sm">{gate.actionDescription}</p>
      {gate.riskLevel ? <p className="mt-1 text-xs font-medium text-warning">{gate.riskLevel[0]}{gate.riskLevel.slice(1).toLowerCase()} risk</p> : null}
      {gate.parameterSummary && Object.keys(gate.parameterSummary).length > 0 ? (
        <div className="mt-2">
          <InsetKeyValues entries={gate.parameterSummary} />
        </div>
      ) : null}
      <div className="mt-2.5 flex justify-end gap-2">
        <Button
          type="button"
          size="sm"
          variant="outline"
          disabled={!pending || !onDecide || !allowReject}
          onClick={() => void decide(false)}
        >
          Reject
        </Button>
        <Button
          type="button"
          size="sm"
          disabled={!pending || !onDecide}
          onClick={() => void decide(true)}
        >
          Approve
        </Button>
      </div>
    </Container>
  );
}
