// Live host resolves package prompts and appends to its assistant runtime.
import { useAui } from "@assistant-ui/react";
import { useDemo } from "@/api/useDemo";
import { ReactiveWelcomeView } from "./ReactiveWelcomeView";

export function ReactiveWelcome() {
  const aui = useAui();
  const { package: loadedPackage } = useDemo();
  return <ReactiveWelcomeView examplePrompts={loadedPackage?.examplePrompts ?? []}
    onAsk={text => aui.thread.append({ role: "user", content: [{ type: "text", text }] })} />;
}
