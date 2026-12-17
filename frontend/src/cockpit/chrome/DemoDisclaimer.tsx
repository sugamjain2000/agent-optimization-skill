// The cockpit's bottom-bar disclaimer comes from the selected package's
// brand, never from copy in code: the room reads whatever the package
// says about itself (companion-design-library L2, invariant 4). Nothing
// renders until the descriptor loads; no fallback wording exists.
import { useDemo } from "@/api/useDemo";
import { DisclaimerView } from "./DisclaimerView";

export function DemoDisclaimer() {
  const { package: loadedPackage } = useDemo();
  const disclaimer = loadedPackage?.brand.disclaimer ?? "";
  return <DisclaimerView disclaimer={disclaimer} />;
}
