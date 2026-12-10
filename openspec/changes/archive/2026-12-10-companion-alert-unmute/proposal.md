# Proposal: Companion Alert Unmute via `alert.mute` (`duration_s <= 0`)

## Summary
Allow mobile companion clients to clear an active alert mute rule on desktop by sending the existing v3 `alert.mute` feedback command with `duration_s <= 0` (e.g. `0`), avoiding any wire schema break while keeping mobile Notification Settings "Unmute" in sync with desktop `FamiliarityStore`.
