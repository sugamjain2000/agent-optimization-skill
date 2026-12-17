import { Button, buttonVariants } from "@/baseline/components/ui/button";
import { cn } from "@/baseline/lib/utils";

/** The startable presenter audio transports (`audio_transport` on the
 * presenter start-call request). */
export type ConsoleAudioTransport = "browser_microphone" | "twilio_phone";

/** The operator's runtime pick of the call's audio source — only mounted when
 * the surface composes `transport = "chooser"` (spec: uim-connector-transport).
 * "Paired browser" is a navigation affordance to the paired room, not a
 * presenter start transport: a presenter-owned call cannot carry it. */
export function AudioTransportChooser({
  value,
  onChange,
  phoneAvailable = false,
  pairedAvailable = false,
  pairedSeating = true,
  disabled = false,
}: {
  value: ConsoleAudioTransport;
  onChange: (transport: ConsoleAudioTransport) => void;
  phoneAvailable?: boolean;
  pairedAvailable?: boolean;
  pairedSeating?: boolean;
  disabled?: boolean;
}) {
  return (
    <div className="grid gap-1.5">
      <p className="text-xs text-muted-foreground">Caller audio</p>
      <div
        role="group"
        aria-label="Caller audio transport"
        className={cn("grid gap-2", pairedSeating ? "grid-cols-3" : "grid-cols-2")}
      >
        <Button
          size="sm"
          variant={value === "browser_microphone" ? "secondary" : "outline"}
          disabled={disabled}
          aria-pressed={value === "browser_microphone"}
          title="The caller speaks through this browser's microphone"
          onClick={() => onChange("browser_microphone")}
        >
          Browser mic
        </Button>
        {pairedSeating ? (
          pairedAvailable ? (
            <a
              className={cn(buttonVariants({ variant: "outline", size: "sm" }), "w-full")}
              href="/join.html"
              title="The caller joins from a second browser in the paired room"
            >
              Paired browser
            </a>
          ) : (
            <Button
              size="sm"
              variant="outline"
              disabled
              title="The paired room is not running on this deployment"
            >
              Paired browser
            </Button>
          )
        ) : null}
        <Button
          size="sm"
          variant={value === "twilio_phone" ? "secondary" : "outline"}
          disabled={disabled || !phoneAvailable}
          aria-pressed={value === "twilio_phone"}
          title={phoneAvailable
            ? "The caller dials the configured phone number"
            : "Phone-in is not configured on this deployment"}
          onClick={() => onChange("twilio_phone")}
        >
          Phone
        </Button>
      </div>
      {value === "twilio_phone" ? (
        <p className="text-xs text-muted-foreground">
          Start the call, then the caller joins by dialing the phone number.
        </p>
      ) : null}
    </div>
  );
}
