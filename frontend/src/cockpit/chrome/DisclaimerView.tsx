interface DisclaimerViewProps {
  disclaimer: string;
}

export function DisclaimerView({ disclaimer }: DisclaimerViewProps) {
  return disclaimer ? <span data-testid="package-disclaimer">{disclaimer}</span> : null;
}
