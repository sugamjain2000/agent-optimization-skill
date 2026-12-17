// Live compatibility wrapper. Replay imports CrmPanelView directly.
import { useDemo } from "@/api/useDemo";
import { CrmPanelView, type CustomerContext } from "./CrmPanelView";

export type { CustomerContext } from "./CrmPanelView";

export function CrmPanel({ active = false, customer }: { active?: boolean; customer?: CustomerContext }) {
  const { package: loadedPackage } = useDemo();
  return <CrmPanelView active={active} customer={customer ?? loadedPackage?.customerCard} />;
}
