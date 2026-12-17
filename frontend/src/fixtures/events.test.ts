import { fixtureScenarios, samplesByType } from "./events";

test("every scenario has contiguous sequences starting at 1", () => {
  for (const [name, events] of Object.entries(fixtureScenarios)) {
    events.forEach((entry, index) => {
      expect(entry.sequence, `${name}[${index}]`).toBe(index + 1);
      expect(entry.schemaVersion).toBe("companion_event_v1");
    });
  }
});

test("the scenarios exercise every sampled payload type", () => {
  const covered = new Set(
    Object.values(fixtureScenarios)
      .flat()
      .map((entry) => entry.payload.type),
  );
  // samplesByType is compile-time exhaustive against the kit's payload
  // union (satisfies Record<CorePayloadType, ...>) — this guards the
  // scenarios themselves against dropping coverage.
  for (const type of Object.keys(samplesByType)) {
    expect(covered, `scenario coverage for ${type}`).toContain(type);
  }
});
