import { act, cleanup, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { UimAssistPanel } from "./UimAssistPanel";
import { loadUiModule } from "@gecx/companion-kit/uim/moduleRuntime";

vi.mock("@gecx/companion-kit/uim/moduleRuntime", () => ({ loadUiModule: vi.fn() }));

const CONVERSATION = "projects/console/locations/us/conversations/call-123";
const STANDBY = "projects/console/locations/us/conversations/standby";
const PROFILE = "projects/console/locations/us/conversationProfiles/prof";

class FakeConnector {
  static instances: FakeConnector[] = [];
  init = vi.fn(async () => undefined);
  subscribeToEventBasedConversation = vi.fn();
  unsubscribeFromEventBasedConversation = vi.fn();
  setAuthToken = vi.fn();
  disconnect = vi.fn();
  constructor() { FakeConnector.instances.push(this); }
}

function renderPanel(overrides: Partial<Parameters<typeof UimAssistPanel>[0]> = {}) {
  return render(<UimAssistPanel
    conversationName={CONVERSATION}
    conversationProfileName={PROFILE}
    notifierToken="token-one"

    {...overrides}
  />);
}

describe("UIM assist panel (connector path)", () => {
  beforeEach(() => {
    FakeConnector.instances = [];
    vi.mocked(loadUiModule).mockResolvedValue();
    window.UiModulesConnector = FakeConnector;
  });
  afterEach(() => {
    vi.useRealTimers();
    cleanup();
    delete window.UiModulesConnector;
    vi.restoreAllMocks();
  });

  it("initializes the connector with the documented config and subscribes the session conversation", async () => {
    const { container } = renderPanel();
    await waitFor(() => expect(container.querySelector('[data-uim-status="ready"]')).not.toBeNull());
    const connector = FakeConnector.instances[0]!;
    expect(connector.init).toHaveBeenCalledExactlyOnceWith(expect.objectContaining({
      channel: "voice",
      agentDesktop: "Custom",
      conversationProfileName: PROFILE,
      apiConfig: { authToken: "token-one", customApiEndpoint: `${window.location.origin}/api/v1/uim/df` },
      eventBasedConfig: expect.objectContaining({ library: "SocketIo" }),
    }));
    const calls = connector.init.mock.calls as unknown as
      Array<[{ eventBasedConfig: { notifierServerEndpoint: string } }]>;
    const notifier = calls[0]![0].eventBasedConfig.notifierServerEndpoint;
    expect(notifier).toBe(`${window.location.origin}/api/v1/uim`);
    expect(connector.subscribeToEventBasedConversation).toHaveBeenCalledExactlyOnceWith(CONVERSATION);
    expect(container.querySelectorAll("agent-assist-companion-agent")).toHaveLength(1);
  });

  it("mounts the standby conversation while no call is bound", async () => {
    const { container } = renderPanel({ conversationName: undefined, standbyConversationName: STANDBY });
    await waitFor(() => expect(container.querySelector('[data-uim-status="ready"]')).not.toBeNull());
    expect(FakeConnector.instances[0]!.subscribeToEventBasedConversation)
      .toHaveBeenCalledExactlyOnceWith(STANDBY);
  });

  it("waits in loading until the notifier token and profile arrive, then mounts once", async () => {
    const { container, rerender } = render(
      <UimAssistPanel conversationName={CONVERSATION} />,
    );
    await act(async () => Promise.resolve());
    expect(screen.getByRole("status")).toHaveTextContent("Loading Agent Assist");
    expect(FakeConnector.instances).toHaveLength(0);
    rerender(<UimAssistPanel conversationName={CONVERSATION}
      conversationProfileName={PROFILE} notifierToken="token-one" />);
    await waitFor(() => expect(container.querySelector('[data-uim-status="ready"]')).not.toBeNull());
    expect(FakeConnector.instances).toHaveLength(1);
  });

  it("keeps the module interactive for an owned cockpit and inert only without ownership", async () => {
    const { container, rerender } = renderPanel({ interactive: false });
    await waitFor(() => expect(container.querySelector('[data-uim-status="ready"]')).not.toBeNull());
    const host = container.querySelector("[data-uim-status]")!;
    expect(host).toHaveAttribute("inert");
    rerender(<UimAssistPanel conversationName={CONVERSATION} conversationProfileName={PROFILE}
      notifierToken="token-one" interactive />);
    await waitFor(() => expect(host).not.toHaveAttribute("inert"));
  });

  it("rotates the notifier token through setAuthToken without remounting", async () => {
    const { container, rerender } = renderPanel();
    await waitFor(() => expect(container.querySelector('[data-uim-status="ready"]')).not.toBeNull());
    const connector = FakeConnector.instances[0]!;
    rerender(<UimAssistPanel conversationName={CONVERSATION} conversationProfileName={PROFILE}
      notifierToken="token-two" />);
    await waitFor(() => expect(connector.setAuthToken).toHaveBeenCalledWith("token-two"));
    expect(FakeConnector.instances).toHaveLength(1);
  });

  it("swaps conversations through the same connector and element", async () => {
    const { container, rerender } = renderPanel();
    await waitFor(() => expect(container.querySelector('[data-uim-status="ready"]')).not.toBeNull());
    const connector = FakeConnector.instances[0]!;
    const next = `${CONVERSATION}-next`;
    rerender(<UimAssistPanel conversationName={next} conversationProfileName={PROFILE}
      notifierToken="token-one" />);
    await waitFor(() => expect(connector.unsubscribeFromEventBasedConversation)
      .toHaveBeenCalledWith(CONVERSATION));
    await waitFor(() => expect(connector.subscribeToEventBasedConversation)
      .toHaveBeenCalledWith(next));
    expect(FakeConnector.instances).toHaveLength(1);
    expect(container.querySelectorAll("agent-assist-companion-agent")).toHaveLength(1);
  });

  it("unsubscribes and disconnects on unmount", async () => {
    const { container, unmount } = renderPanel();
    await waitFor(() => expect(container.querySelector('[data-uim-status="ready"]')).not.toBeNull());
    const connector = FakeConnector.instances[0]!;
    const unsubscribed = connector.unsubscribeFromEventBasedConversation;
    // The connector defers disconnect() ~2s so the module's in-flight
    // subscriptions do not throw when the socket dies; arm fake timers first.
    vi.useFakeTimers();
    unmount();
    expect(unsubscribed).toHaveBeenCalledWith(CONVERSATION);
    vi.advanceTimersByTime(2_000);
    expect(connector.disconnect).toHaveBeenCalled();
    vi.useRealTimers();
  });

  it("reports connector failure without a React fallback", async () => {
    class FailingConnector extends FakeConnector {
      override init = vi.fn(async () => { throw new Error("Connector refused"); });
    }
    window.UiModulesConnector = FailingConnector;
    renderPanel();
    expect(await screen.findByRole("alert")).toHaveTextContent("Connector refused");
  });
});
