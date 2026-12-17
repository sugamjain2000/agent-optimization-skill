import { useId } from "react";

import { Select } from "@/baseline/components/ui/select";
import type { DemoCallerCharacterResponse } from "@/api/contract";

export interface CharacterSelection {
  characterId: string;
  scenarioId: string;
}

interface CallerCharacterPickerProps {
  selection: CharacterSelection;
  onChange: (selection: CharacterSelection) => void;
  /** The selected package's caller briefs (`useDemo()`). Null until the
   * package loads — nothing is selectable before then; there is no
   * fallback copy (companion-design-library invariant 4). */
  characters: DemoCallerCharacterResponse[] | null;
}

// These are presentation choices, not a new API schema. The future room host
// can supply a neutral catalog without coupling its seat to a character.
export function CallerCharacterPicker({ selection, onChange, characters }: CallerCharacterPickerProps) {
  const id = useId();
  const character = characters?.find(entry => entry.id === selection.characterId);
  const scenario = character?.scenarios.find(entry => entry.id === selection.scenarioId);
  const selectClass = "mt-2 w-full bg-background text-control";

  return (
    <div className="flex flex-col gap-6">
      <div>
        <p className="text-overline font-medium uppercase tracking-wide text-muted-foreground">Private caller brief</p>
        <h2 className="mt-2 text-section-title font-medium">Who are you calling as?</h2>
        <p className="mt-2 text-sm leading-6 text-muted-foreground">Pick a character and a scenario, or improvise. Only you see this brief.</p>
      </div>
      {characters === null ? (
        <p className="text-sm text-muted-foreground">Loading caller briefs…</p>
      ) : (
        <>
          <div className="grid gap-4 sm:grid-cols-2">
            <div>
              <label className="text-sm font-medium" htmlFor={`${id}-character`}>Character</label>
              <Select
                id={`${id}-character`}
                className={selectClass}
                value={selection.characterId}
                onChange={event => {
                  const next = characters.find(entry => entry.id === event.target.value);
                  onChange({ characterId: next?.id ?? "open", scenarioId: next?.scenarios[0]?.id ?? "" });
                }}
              >
                <option value="open">Open call — improvise</option>
                {characters.map(entry => <option key={entry.id} value={entry.id}>{entry.name}</option>)}
              </Select>
            </div>
            {character ? (
              <div>
                <label className="text-sm font-medium" htmlFor={`${id}-scenario`}>Scenario</label>
                <Select id={`${id}-scenario`} className={selectClass} value={selection.scenarioId} onChange={event => onChange({ ...selection, scenarioId: event.target.value })}>
                  {character.scenarios.map(entry => <option key={entry.id} value={entry.id}>{entry.title}</option>)}
                </Select>
              </div>
            ) : null}
          </div>
          {character && scenario ? (
            <section className="flex flex-col gap-5 rounded-lg border bg-muted/40 p-5" aria-label="Selected caller brief">
              <div>
                <p className="text-sm font-semibold">{character.name}</p>
                <p className="mt-1 text-sm text-muted-foreground">{character.description}</p>
              </div>
              <div>
                <h3 className="text-overline font-medium uppercase tracking-wide text-muted-foreground">Start with</h3>
                <blockquote className="mt-2 text-lg leading-7">{scenario.opening}</blockquote>
              </div>
              <details>
                <summary className="cursor-pointer text-sm font-medium">Share if the Agent asks</summary>
                <ul className="mt-3 flex list-disc flex-col gap-2 pl-5 text-sm leading-6 text-muted-foreground">
                  {scenario.details.map(detail => <li key={detail}>{detail}</li>)}
                </ul>
              </details>
            </section>
          ) : (
            <div className="rounded-lg border border-dashed p-6">
              <h3 className="text-base font-semibold">Your own story</h3>
              <p className="mt-2 text-sm leading-6 text-muted-foreground">Make up a caller and a reason for calling. Use synthetic details only—no real account information, passwords, or codes.</p>
            </div>
          )}
        </>
      )}
    </div>
  );
}
