"""Provider integration: Dialogflow / Agent Assist REST calls and the
normalizer that turns provider responses into ``companion_event_v1``
payloads. Everything DLP-sensitive is handled here: resource names are
reduced to opaque tails, text is bounded, and provider error messages
never travel past this package as anything but typed codes."""
