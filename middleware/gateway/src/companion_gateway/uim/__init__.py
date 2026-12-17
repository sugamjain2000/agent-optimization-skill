"""Google UI Modules connector substrate (spec: uim-connector-transport).

Ported from the aa-companion-voice-pilot ``uim_connector`` package: a
Socket.IO notifier that relays raw provider events to rooms keyed by the
bound provider conversation, a session-bound token route, an allow-listed
Dialogflow proxy with ADC auth, and a reserved standby conversation answered
locally. Console access authority replaces the pilot's portal session.
"""
