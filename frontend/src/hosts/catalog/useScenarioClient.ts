// A kit client per catalog scenario: the fixture envelopes replay into a
// mock-transport HeadlessCompanionClient, so the catalog consumes the kit
// exactly as a live customer would — state from the client, actions to
// the client (mock transport answers them locally, which makes catalog
// interactions visibly do something).
import {
  HeadlessCompanionClient,
  type CompanionClientState,
  type CompanionEnvelopeV1,
} from "@gecx/companion-kit";
import { useEffect, useMemo, useState } from "react";

import type { CockpitActions } from "../../cockpit/CockpitGrid";
import { buildKitActions } from "../../state/kitActions";

export function useScenarioClient(events: CompanionEnvelopeV1[]): {
  client: HeadlessCompanionClient;
  assist: CompanionClientState;
  actions: CockpitActions;
} {
  const client = useMemo(() => {
    const created = new HeadlessCompanionClient({
      baseUrl: "mock://catalog",
      conversationId: events[0]?.conversationId ?? "conv_none",
      transport: "mock",
    });
    for (const envelope of [...events].sort((a, b) => a.sequence - b.sequence)) {
      created.ingestEnvelope(envelope);
    }
    return created;
  }, [events]);

  const [assist, setAssist] = useState(client.state);
  useEffect(() => {
    setAssist(client.state);
    return client.subscribe(setAssist);
  }, [client]);

  const actions = useMemo(() => buildKitActions(client), [client]);

  return { client, assist, actions };
}
