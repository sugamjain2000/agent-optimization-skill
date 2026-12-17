import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { WorkflowCard } from "./proactive/WorkflowCard";

afterEach(() => {
  cleanup();
});

describe("WorkflowCard Private GA step types and interactive controls", () => {
  it("renders step_type badge, Required verbatim badge, and suggested_reply with insert action", () => {
    const onUseReply = vi.fn();
    render(
      <WorkflowCard
        onUseReply={onUseReply}
        workflow={{
          workflowId: "order_dispute_resolution",
          workflowDisplayName: "Order Dispute Resolution",
          executionState: "RUNNING",
          activeStepId: "collect_order",
          steps: [
            {
              stepId: "collect_order",
              stepTitle: "Collect Order Number",
              description: "Ask the customer for their Cymbal order ID.",
              state: "ACTIVE",
              step_type: "INFORMATION_COLLECTION",
              verbatim: true,
              suggested_reply: "May I have your order number?",
            },
          ],
        }}
      />,
    );

    expect(screen.getByText("Information Collection")).toHaveAttribute(
      "data-step-type",
      "INFORMATION_COLLECTION",
    );
    expect(screen.getByText("Required")).toHaveAttribute("data-verbatim-badge");
    expect(screen.getByText("May I have your order number?")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Use reply" }));
    expect(onUseReply).toHaveBeenCalledWith(
      "collect_order",
      "May I have your order number?",
    );
  });

  it("renders suggestedWorkflows launcher when no workflow is running and triggers onStartWorkflow", () => {
    const onStartWorkflow = vi.fn();
    render(
      <WorkflowCard
        suggestedWorkflows={[
          {
            workflowId: "card_decline_sop",
            displayName: "Card Decline SOP",
            description: "Verify substantiation status and unlock card.",
          },
        ]}
        onStartWorkflow={onStartWorkflow}
      />,
    );

    expect(screen.getByText("Suggested workflow")).toBeVisible();
    expect(screen.getByText("Card Decline SOP")).toBeVisible();
    fireEvent.click(screen.getByRole("button", { name: "Start workflow" }));
    expect(onStartWorkflow).toHaveBeenCalledWith("card_decline_sop");
  });

  it("supports interactive variable editing, step completion, revert, output mappings, and exit", () => {
    const onEditVariables = vi.fn();
    const onCompleteStep = vi.fn();
    const onRevertStep = vi.fn();
    const onExitWorkflow = vi.fn();

    render(
      <WorkflowCard
        onEditVariables={onEditVariables}
        onCompleteStep={onCompleteStep}
        onRevertStep={onRevertStep}
        onExitWorkflow={onExitWorkflow}
        workflow={{
          workflowId: "card_decline_sop",
          workflowDisplayName: "Card Decline SOP",
          executionState: "RUNNING",
          activeStepId: "collect_claim",
          steps: [
            {
              stepId: "verify_member",
              stepTitle: "Verify Member Identity",
              state: "DONE",
              stepType: "MANUAL_ACTION",
              outputVariableMappings: { member_id: "$.member.id" },
            },
            {
              stepId: "collect_claim",
              stepTitle: "Collect Claim ID",
              state: "ACTIVE",
              stepType: "INFORMATION_COLLECTION",
              requiredVariables: ["claim_id"],
            },
          ],
        }}
      />,
    );

    expect(screen.getByText("member_id ← $.member.id")).toBeVisible();

    fireEvent.click(screen.getByRole("button", { name: "Revert here" }));
    expect(onRevertStep).toHaveBeenCalledWith("card_decline_sop", "verify_member");

    fireEvent.change(screen.getByLabelText("Enter claim_id"), {
      target: { value: "C-1042" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Save variables" }));
    expect(onEditVariables).toHaveBeenCalledWith("card_decline_sop", "collect_claim", {
      claim_id: "C-1042",
    });

    fireEvent.click(screen.getByRole("button", { name: "Complete step" }));
    expect(onCompleteStep).toHaveBeenCalledWith("card_decline_sop", "collect_claim", {
      claim_id: "C-1042",
    });

    fireEvent.click(screen.getByRole("button", { name: "Exit" }));
    expect(onExitWorkflow).toHaveBeenCalledWith("card_decline_sop");
  });

  it("renders Confirm action on active SYSTEM_ACTION steps", () => {
    const onCompleteStep = vi.fn();
    render(
      <WorkflowCard
        onCompleteStep={onCompleteStep}
        workflow={{
          workflowId: "card_decline_sop",
          workflowDisplayName: "Card Decline SOP",
          executionState: "RUNNING",
          activeStepId: "lift_hold",
          steps: [
            {
              stepId: "lift_hold",
              stepTitle: "Lift Card Hold",
              state: "ACTIVE",
              stepType: "SYSTEM_ACTION",
            },
          ],
        }}
      />,
    );

    fireEvent.click(screen.getByRole("button", { name: "Confirm action" }));
    expect(onCompleteStep).toHaveBeenCalledWith("card_decline_sop", "lift_hold");
  });
});
