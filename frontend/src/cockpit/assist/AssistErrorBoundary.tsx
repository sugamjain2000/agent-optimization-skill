import { Component, type ReactNode } from "react";
import { Button } from "@/baseline/components/ui/button";

/** A failed assistance renderer must not take away the call or transcript. */
export class AssistErrorBoundary extends Component<{ children: ReactNode }, { failed: boolean }> {
  state = { failed: false };
  static getDerivedStateFromError() { return { failed: true }; }
  render() {
    if (!this.state.failed) return this.props.children;
    return <section className="flex h-full flex-col items-start gap-3 rounded-xl border bg-card p-4 text-card-foreground">
      <p role="alert" className="text-sm">Assistance could not be displayed.</p>
      <Button variant="outline" onClick={() => this.setState({ failed: false })}>Retry assistance</Button>
    </section>;
  }
}
