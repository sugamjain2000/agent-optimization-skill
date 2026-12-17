"""Replay-through-notifier runtime: tape, notifier, player, local proxy.

The modules here deliver an authored pack through the same transport a live
Agent Assist runtime uses — a Socket.IO notifier room and a module-initiated
REST proxy — rather than any in-page replay bridge. The tape compiles at pack
load; the player drives a cursor over it; the proxy answers the module's own
Dialogflow-shaped calls locally. Nothing reaches an upstream provider.
"""
