// SOP / Guided Workflow card: Private GA step machine with suggestedWorkflows
// launcher, per-step guidance, verbatim replies, outputVariableMappings,
// variable capture/editing, step completion/confirmation, revert, and exit.
import type {
  GuidanceItem,
  StepState,
  WorkflowExecutionStep,
  WorkflowState,
  WorkflowStepType,
} from "@gecx/companion-kit/replay";
import { Check, CircleDashed, ListChecks, Loader2, X } from "lucide-react";
import { useState, type ReactNode } from "react";

import { Button } from "@/baseline/components/ui/button";
import { Input } from "@/baseline/components/ui/input";
import { cn } from "@/baseline/lib/utils";

type CompanionSuggestedWorkflow = NonNullable<GuidanceItem["suggestedWorkflows"]>[number];

const STEP_TYPE_LABELS: Partial<Record<WorkflowStepType, string>> = {
  SYSTEM_ACTION: "System Action",
  INFORMATION_COLLECTION: "Information Collection",
  MANUAL_ACTION: "Manual Action",
  INFORMATIONAL_MESSAGE: "Informational Message",
  END_WORKFLOW: "End Workflow",
};

function resolveStepType(step: WorkflowExecutionStep): WorkflowStepType | undefined {
  const raw = step.stepType ?? step.step_type;
  if (raw && raw !== "STEP_TYPE_UNSPECIFIED") {
    return raw;
  }
  const legacy = step.action?.type;
  if (legacy === "INFO_COLLECTION" || legacy === "INFORMATION_COLLECTION") {
    return "INFORMATION_COLLECTION";
  }
  if (
    legacy === "SYSTEM_ACTION" ||
    legacy === "MANUAL_ACTION" ||
    legacy === "INFORMATIONAL_MESSAGE" ||
    legacy === "END_WORKFLOW"
  ) {
    return legacy;
  }
  return undefined;
}

function resolveSuggestedReply(step: WorkflowExecutionStep): string | undefined {
  const reply =
    step.suggestedReply ?? step.suggested_reply ?? step.messageSuggestionConfig?.content;
  return typeof reply === "string" && reply.trim() ? reply.trim() : undefined;
}

function isStepVerbatim(step: WorkflowExecutionStep): boolean {
  return Boolean(step.verbatim || step.messageSuggestionConfig?.verbatim);
}

function resolveStepInstruction(step: WorkflowExecutionStep): string | undefined {
  const text = step.instruction || step.humanAgentAction?.instruction || step.description;
  return typeof text === "string" && text.trim() ? text : undefined;
}

function StepMetaBadges({
  step,
  trailing,
}: {
  step: WorkflowExecutionStep;
  trailing?: ReactNode | undefined;
}) {
  const stepType = resolveStepType(step);
  const label = stepType ? STEP_TYPE_LABELS[stepType] : undefined;
  const verbatim = isStepVerbatim(step);
  if (!label && !verbatim && !trailing) {
    return null;
  }
  return (
    <div className="mt-1 flex flex-wrap items-center gap-1.5">
      {label ? (
        <span
          data-step-type={stepType}
          className="rounded-sm bg-muted px-1.5 py-0.5 text-xs font-medium text-muted-foreground"
        >
          {label}
        </span>
      ) : null}
      {verbatim ? (
        <span
          data-verbatim-badge
          className="rounded-sm bg-primary/10 px-1.5 py-0.5 text-xs font-semibold text-primary"
        >
          Required
        </span>
      ) : null}
      {trailing}
    </div>
  );
}

function StepSuggestedReply({
  step,
  onUseReply,
}: {
  step: WorkflowExecutionStep;
  onUseReply?: ((stepId: string | undefined, text: string) => void) | undefined;
}) {
  const reply = resolveSuggestedReply(step);
  if (!reply) {
    return null;
  }
  return (
    <div className="mt-1.5 flex items-start justify-between gap-2 rounded-md border bg-muted/40 p-2">
      <p className="text-xs text-foreground">{reply}</p>
      {onUseReply ? (
        <Button
          type="button"
          size="sm"
          variant="outline"
          onClick={() => onUseReply(step.stepId, reply)}
          className="h-6 shrink-0 px-2 text-xs"
        >
          Use reply
        </Button>
      ) : null}
    </div>
  );
}

function StepOutputMappings({ step }: { step: WorkflowExecutionStep }) {
  const outputMappings = step.outputVariableMappings ?? {};
  const entries = Object.entries(outputMappings);
  if (entries.length === 0) return null;
  return (
    <div className="mt-1 flex flex-wrap gap-1">
      {entries.map(([key, sourcePath]) => (
        <span
          key={key}
          className="rounded-sm bg-muted px-1.5 py-0.5 font-mono text-xs text-muted-foreground"
        >
          {key} ← {sourcePath}
        </span>
      ))}
    </div>
  );
}

function StepCollectedVariables({
  collected,
}: {
  collected: Record<string, unknown>;
}) {
  const entries = Object.entries(collected);
  if (entries.length === 0) return null;
  return (
    <div className="mt-1 flex flex-wrap gap-1">
      {entries.map(([key, value]) => (
        <span
          key={key}
          className="rounded-sm bg-muted px-1.5 py-0.5 font-mono text-xs text-muted-foreground"
        >
          {key}: {String(value)}
        </span>
      ))}
    </div>
  );
}

function StepIcon({ state }: { state: StepState }) {
  if (state === "DONE") {
    return <Check className="size-3.5 text-success" />;
  }
  if (state === "ACTIVE") {
    return <Loader2 className="size-3.5 text-primary" />;
  }
  if (state === "FAILED") {
    return <X className="size-3.5 text-destructive" />;
  }
  return <CircleDashed className="size-3.5 text-muted-foreground" />;
}

function CaptureField({
  variable,
  onCapture,
}: {
  variable: string;
  onCapture?: ((key: string, value: string) => void) | undefined;
}) {
  const [value, setValue] = useState("");
  const submit = () => {
    const trimmed = value.trim();
    if (!trimmed || !onCapture) {
      return;
    }
    onCapture(variable, trimmed);
    setValue("");
  };
  return (
    <div className="mt-1.5 flex items-center gap-1">
      <Input
        type="text"
        disabled={!onCapture}
        value={value}
        onChange={(event) => setValue(event.target.value)}
        onKeyDown={(event) => {
          if (event.key === "Enter") {
            event.preventDefault();
            submit();
          }
        }}
        placeholder={variable.replace(/_/g, " ")}
        aria-label={`Capture ${variable}`}
        className="h-auto min-w-0 flex-1 bg-transparent px-2 py-1 font-mono text-xs placeholder:font-sans focus-visible:ring-1"
      />
      <Button
        type="button"
        size="icon"
        variant="outline"
        aria-label={`Submit ${variable}`}
        disabled={!onCapture || !value.trim()}
        onClick={submit}
        className="size-7 shrink-0"
      >
        <Check className="size-3.5" />
      </Button>
    </div>
  );
}

function SuggestedWorkflowLauncher({
  suggestions,
  onStartWorkflow,
}: {
  suggestions: CompanionSuggestedWorkflow[];
  onStartWorkflow?: ((workflowId: string) => void) | undefined;
}) {
  return (
    <>
      {suggestions.map((item) => {
        const title = item.displayName ?? item.workflowTitle ?? item.workflowId;
        const description = item.description ?? item.workflowDescription;
        return (
          <article
            key={item.workflowId}
            className="rounded-lg border bg-card p-3 text-card-foreground shadow-(--elevation-raised)"
          >
            <div className="flex items-start justify-between gap-2">
              <div className="min-w-0">
                <span className="inline-block rounded-sm bg-secondary px-1.5 py-0.5 text-xs font-medium text-secondary-foreground">
                  Suggested workflow
                </span>
                <h3 className="mt-1 text-sm font-semibold">{title}</h3>
                {description ? (
                  <p className="mt-0.5 text-xs text-muted-foreground">{description}</p>
                ) : null}
              </div>
              {onStartWorkflow ? (
                <Button
                  type="button"
                  size="sm"
                  onClick={() => onStartWorkflow(item.workflowId)}
                  className="h-7 shrink-0 px-2.5 text-xs"
                >
                  Start workflow
                </Button>
              ) : null}
            </div>
          </article>
        );
      })}
    </>
  );
}

function StepInteractiveControls({
  workflow,
  step,
  stepDraft,
  onDraftChange,
  onCaptureVariable,
  onEditVariables,
  onCompleteStep,
}: {
  workflow: WorkflowState;
  step: WorkflowExecutionStep;
  stepDraft: Record<string, string>;
  onDraftChange: (varName: string, value: string) => void;
  onCaptureVariable?: ((stepId: string, key: string, value: string) => void) | undefined;
  onEditVariables?: (
    (workflowId: string, stepId: string, variables: Record<string, string>) => void
  ) | undefined;
  onCompleteStep?: (
    (workflowId: string, stepId: string, variables?: Record<string, string>) => void
  ) | undefined;
}) {
  const isActive = step.state === "ACTIVE" && workflow.executionState === "RUNNING";
  if (!isActive) return null;

  const collected = step.collectedVariables ?? step.stepVariables ?? {};
  const stepType = resolveStepType(step);
  const requiredVars =
    step.requiredVariables ?? step.variables?.map((variable) => variable.name) ?? [];
  const missingVariables = requiredVars.filter((key) => collected[key] == null);

  if (
    stepType === "INFORMATION_COLLECTION" &&
    requiredVars.length > 0 &&
    (onEditVariables || onCompleteStep)
  ) {
    return (
      <div className="mt-1.5 space-y-1.5">
        {requiredVars.map((varName) => (
          <Input
            key={varName}
            type="text"
            aria-label={`Enter ${varName}`}
            placeholder={`Enter ${varName}`}
            value={stepDraft[varName] ?? String(collected[varName] ?? "")}
            onChange={(event) => onDraftChange(varName, event.target.value)}
            className="h-7 bg-background px-2 py-1 text-xs"
          />
        ))}
        <div className="flex flex-wrap gap-1.5">
          {onEditVariables ? (
            <Button
              type="button"
              size="sm"
              variant="secondary"
              onClick={() => onEditVariables(workflow.workflowId, step.stepId, stepDraft)}
              className="h-6 px-2 text-xs"
            >
              Save variables
            </Button>
          ) : null}
          {onCompleteStep ? (
            <Button
              type="button"
              size="sm"
              onClick={() => onCompleteStep(workflow.workflowId, step.stepId, stepDraft)}
              className="h-6 px-2 text-xs"
            >
              Complete step
            </Button>
          ) : null}
        </div>
      </div>
    );
  }

  if (missingVariables.length > 0) {
    return (
      <>
        {missingVariables.map((key) => (
          <CaptureField
            key={key}
            variable={key}
            onCapture={
              onCaptureVariable
                ? (name, value) => onCaptureVariable(step.stepId, name, value)
                : undefined
            }
          />
        ))}
      </>
    );
  }

  if (
    (stepType === "MANUAL_ACTION" ||
      stepType === "INFORMATIONAL_MESSAGE" ||
      (stepType === "INFORMATION_COLLECTION" && requiredVars.length === 0)) &&
    onCompleteStep
  ) {
    return (
      <div className="mt-1.5">
        <Button
          type="button"
          size="sm"
          onClick={() => onCompleteStep(workflow.workflowId, step.stepId)}
          className="h-6 px-2 text-xs"
        >
          Complete step
        </Button>
      </div>
    );
  }

  if (stepType === "SYSTEM_ACTION" && onCompleteStep) {
    return (
      <div className="mt-1.5">
        <Button
          type="button"
          size="sm"
          onClick={() => onCompleteStep(workflow.workflowId, step.stepId)}
          className="h-6 px-2 text-xs"
        >
          Confirm action
        </Button>
      </div>
    );
  }

  return null;
}

/** Custom UI progress remains visible above the current workflow step. */
function WorkflowProgress({
  workflow,
  hasTypedSteps,
  onExitWorkflow,
  onRevertStep,
}: {
  workflow: WorkflowState;
  hasTypedSteps: boolean;
  onExitWorkflow?: ((workflowId: string) => void) | undefined;
  onRevertStep?: ((workflowId: string, stepId: string) => void) | undefined;
}) {
  const activeIndex = workflow.steps.findIndex((step) => step.stepId === workflow.activeStepId);
  const active = workflow.steps[activeIndex];
  const complete = workflow.executionState === "COMPLETED";
  return (
    <div className="sticky top-0 z-10 bg-card">
      <header className="flex items-center gap-2 border-b px-4 py-3">
        <ListChecks aria-hidden="true" className="size-5 shrink-0 text-primary" />
        <h3 className="text-sm font-semibold">{workflow.workflowDisplayName}</h3>
        <span className="ml-auto shrink-0 text-xs text-muted-foreground">
          {complete
            ? "Completed"
            : workflow.executionState === "MANUALLY_EXITED"
              ? "Exited"
              : `Step ${Math.max(1, activeIndex + 1)} of ${workflow.steps.length}`}
        </span>
        {hasTypedSteps && onExitWorkflow && workflow.executionState === "RUNNING" ? (
          <Button
            type="button"
            size="sm"
            variant="outline"
            onClick={() => onExitWorkflow(workflow.workflowId)}
            className="h-6 px-2 text-xs"
          >
            Exit
          </Button>
        ) : null}
      </header>
      <ol aria-label="Workflow steps" className="grid grid-cols-4 gap-2 border-b bg-muted/30 p-3">
        {workflow.steps.map((step, index) => {
          const canRevert =
            step.state === "DONE" &&
            Boolean(resolveStepType(step)) &&
            Boolean(onRevertStep) &&
            workflow.executionState === "RUNNING";
          return (
            <li
              key={step.stepId}
              aria-current={!complete && step.stepId === active?.stepId ? "step" : undefined}
              className={cn(
                "flex flex-col items-start gap-1 text-xs",
                step.state === "ACTIVE" ? "font-semibold text-primary" : "text-muted-foreground",
              )}
            >
              <span
                className={cn(
                  "flex size-6 items-center justify-center rounded-full border",
                  step.state === "ACTIVE" && "border-primary bg-primary text-primary-foreground",
                )}
              >
                {step.state === "DONE" ? (
                  <Check aria-label="Completed" className="size-3.5 text-success" />
                ) : (
                  index + 1
                )}
              </span>
              <span>{step.stepTitle}</span>
              {canRevert ? (
                <button
                  type="button"
                  onClick={() => onRevertStep?.(workflow.workflowId, step.stepId)}
                  className="rounded-sm border px-1.5 py-0.5 text-overline font-normal text-muted-foreground hover:bg-muted"
                >
                  Revert here
                </button>
              ) : null}
            </li>
          );
        })}
      </ol>
    </div>
  );
}

interface WorkflowCardProps {
  workflow?: WorkflowState | null | undefined;
  suggestedWorkflows?: CompanionSuggestedWorkflow[] | undefined;
  presentation?: boolean | undefined;
  children?: ReactNode | undefined;
  onCaptureVariable?: ((stepId: string, key: string, value: string) => void) | undefined;
  onUseReply?: ((stepId: string | undefined, text: string) => void) | undefined;
  onStartWorkflow?: ((workflowId: string) => void) | undefined;
  onCompleteStep?: (
    (workflowId: string, stepId: string, variables?: Record<string, string>) => void
  ) | undefined;
  onRevertStep?: ((workflowId: string, stepId: string) => void) | undefined;
  onEditVariables?: (
    (workflowId: string, stepId: string, variables: Record<string, string>) => void
  ) | undefined;
  onExitWorkflow?: ((workflowId: string) => void) | undefined;
}

export function WorkflowCard({
  workflow,
  suggestedWorkflows,
  onCaptureVariable,
  onUseReply,
  onStartWorkflow,
  onCompleteStep,
  onRevertStep,
  onEditVariables,
  onExitWorkflow,
  presentation = false,
  children,
}: WorkflowCardProps) {
  const [draftVariables, setDraftVariables] = useState<Record<string, Record<string, string>>>({});
  const suggestions = suggestedWorkflows ?? workflow?.suggestedWorkflows ?? [];
  const showLauncher =
    suggestions.length > 0 && (!workflow || workflow.executionState !== "RUNNING");
  const hasTypedSteps = Boolean(
    workflow?.steps.some((step) => resolveStepType(step) !== undefined),
  );

  if (!workflow && !showLauncher) return null;

  const draftKeyFor = (wf: WorkflowState, stepId: string) =>
    JSON.stringify([wf.workflowId, wf.executionId ?? 1, stepId]);

  const updateDraft = (wf: WorkflowState, stepId: string, varName: string, value: string) => {
    const key = draftKeyFor(wf, stepId);
    setDraftVariables((prev) => ({
      ...prev,
      [key]: {
        ...(prev[key] ?? {}),
        [varName]: value,
      },
    }));
  };

  if (presentation && workflow) {
    const activeIndex = workflow.steps.findIndex((step) => step.stepId === workflow.activeStepId);
    const active = workflow.steps[activeIndex];
    const complete = workflow.executionState === "COMPLETED";
    const activeCollected = active?.collectedVariables ?? active?.stepVariables ?? {};
    const activeInstruction = active ? resolveStepInstruction(active) : undefined;
    return (
      <div className="space-y-2">
        {showLauncher ? (
          <SuggestedWorkflowLauncher
            suggestions={suggestions}
            onStartWorkflow={onStartWorkflow}
          />
        ) : null}
        <article
          aria-label="Workflow"
          data-presentation-workflow
          className="rounded-lg border bg-card text-card-foreground shadow-(--elevation-raised)"
        >
          <WorkflowProgress
            workflow={workflow}
            hasTypedSteps={hasTypedSteps}
            onExitWorkflow={onExitWorkflow}
            onRevertStep={onRevertStep}
          />
          <section aria-label="Current workflow step" className="space-y-3 p-4">
            <h4 className="text-sm font-semibold">
              {complete ? "Workflow complete" : active?.stepTitle}
            </h4>
            {active ? <StepMetaBadges step={active} /> : null}
            {active ? <StepSuggestedReply step={active} onUseReply={onUseReply} /> : null}
            {active ? <StepOutputMappings step={active} /> : null}
            {active ? <StepCollectedVariables collected={activeCollected} /> : null}
            {active ? (
              <StepInteractiveControls
                workflow={workflow}
                step={active}
                stepDraft={draftVariables[draftKeyFor(workflow, active.stepId)] ?? {}}
                onDraftChange={(varName, value) =>
                  updateDraft(workflow, active.stepId, varName, value)
                }
                onCaptureVariable={onCaptureVariable}
                onEditVariables={onEditVariables}
                onCompleteStep={onCompleteStep}
              />
            ) : null}
            {children ??
              (activeInstruction ? (
                <p className="text-sm text-muted-foreground">{activeInstruction}</p>
              ) : null)}
          </section>
        </article>
      </div>
    );
  }

  return (
    <div className="space-y-2">
      {showLauncher ? (
        <SuggestedWorkflowLauncher
          suggestions={suggestions}
          onStartWorkflow={onStartWorkflow}
        />
      ) : null}
      {workflow ? (
        <article className="rounded-lg border bg-card p-3 text-card-foreground shadow-(--elevation-raised)">
          <div className="flex items-baseline gap-2">
            <h3 className="text-sm font-semibold">{workflow.workflowDisplayName}</h3>
            <span className="ml-auto text-xs text-muted-foreground">
              {workflow.steps.filter((step) => step.state === "DONE").length}/
              {workflow.steps.length}
            </span>
            {hasTypedSteps && onExitWorkflow && workflow.executionState === "RUNNING" ? (
              <Button
                type="button"
                size="sm"
                variant="outline"
                onClick={() => onExitWorkflow(workflow.workflowId)}
                className="h-6 px-2 text-xs"
              >
                Exit
              </Button>
            ) : null}
          </div>
          <ol className="mt-2 space-y-1.5">
            {workflow.steps.map((step) => {
              const collected = step.collectedVariables ?? step.stepVariables ?? {};
              const stepType = resolveStepType(step);
              const instruction = resolveStepInstruction(step);
              const canRevert =
                step.state === "DONE" &&
                Boolean(stepType) &&
                Boolean(onRevertStep) &&
                workflow.executionState === "RUNNING";
              return (
                <li key={step.stepId} className="flex gap-2">
                  <span className="mt-0.5 shrink-0">
                    <StepIcon state={step.state} />
                  </span>
                  <div className="min-w-0 flex-1">
                    <div className="flex flex-wrap items-center gap-1.5">
                      <p
                        className={cn(
                          "text-sm",
                          step.state === "DONE" && "text-muted-foreground",
                          step.state === "ACTIVE" && "font-medium",
                        )}
                      >
                        {step.stepTitle}
                      </p>
                      {canRevert ? (
                        <button
                          type="button"
                          onClick={() => onRevertStep?.(workflow.workflowId, step.stepId)}
                          className="ml-auto rounded-sm border px-1.5 py-0.5 text-xs text-muted-foreground hover:bg-muted"
                        >
                          Revert here
                        </button>
                      ) : null}
                    </div>
                    <StepMetaBadges step={step} />
                    {step.state === "ACTIVE" && instruction ? (
                      <p className="mt-0.5 text-xs text-muted-foreground">{instruction}</p>
                    ) : null}
                    {step.state === "ACTIVE" ? (
                      <StepSuggestedReply step={step} onUseReply={onUseReply} />
                    ) : null}
                    <StepOutputMappings step={step} />
                    <StepCollectedVariables collected={collected} />
                    <StepInteractiveControls
                      workflow={workflow}
                      step={step}
                      stepDraft={draftVariables[draftKeyFor(workflow, step.stepId)] ?? {}}
                      onDraftChange={(varName, value) =>
                        updateDraft(workflow, step.stepId, varName, value)
                      }
                      onCaptureVariable={onCaptureVariable}
                      onEditVariables={onEditVariables}
                      onCompleteStep={onCompleteStep}
                    />
                  </div>
                </li>
              );
            })}
          </ol>
        </article>
      ) : null}
    </div>
  );
}
