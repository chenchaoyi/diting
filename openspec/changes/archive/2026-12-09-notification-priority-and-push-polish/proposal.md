# Proposal: Precision APNs Critical Priority & Interruption-Level Routing

## Why
Currently `relay/src/apns.js` forces every `category === "insight"` push to `interruption-level: "time-sensitive"` because desktop `CompanionSink` never forwards a `critical` boolean hint. As a result, low-priority informational insights (`band_steering`, `latency_without_loss`, `camera_session`) break through iOS Focus and Sleep modes.

## What Changes
- Desktop `CompanionSink` + `RelayClient` propagate `push.critical = true` only when `type == "insight"` and `severity == "critical"` (true security threats such as `evil_twin`, `deauth_storm`, `follows_you`, `security_downgrade`).
- Relay `buildPushPayload()` sets `interruption-level: "time-sensitive"` solely when `opts.critical` is true; non-critical insights default to `"active"` so iOS Focus/Sleep modes are respected.

## Impact
- Backward-compatible additive boolean field on the non-stored `push` sibling; sealed envelope wire schema is unchanged (`companion-protocol` untouched).
- Note: Relay production deployment (`cd relay && npm run deploy`) remains a manual maintainer action per `AGENTS.md`.
