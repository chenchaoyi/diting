# companion-bridge Specification

## Purpose
Desktop companion runtime that pairs with a mobile device, filters and encrypts events to the relay, and polls inbound remote commands.

## Requirements

### Requirement: Companion forwarding is opt-in and off by default
diting SHALL NOT send any event off-device until the user has explicitly
paired a companion. With no pairing configured, the event sink SHALL be inert
and no network egress SHALL occur for companion purposes. Even when paired,
forwarding SHALL be suppressible for a single run without unpairing — via the
`DITING_COMPANION=0` environment variable OR the `--no-companion` flag — so the
user can self-test without spamming the paired phone; the self-test capture
harness SHALL force this suppression.

#### Scenario: Unpaired run sends nothing
- **WHEN** diting runs without companion pairing configured
- **THEN** no event is encrypted or transmitted and no relay request is made

#### Scenario: Explicit enable required
- **WHEN** the user has not completed pairing
- **THEN** the `--companion` surface reports "not paired" and offers to start pairing rather than silently activating

#### Scenario: Paired run muted for self-test
- **WHEN** diting runs while paired but with `--no-companion` (or `DITING_COMPANION=0`)
- **THEN** the sink is not built, no event is forwarded to the relay, and the on-disk pairing is left intact

### Requirement: Pairing generates a channel and renders a QR in the TUI
The pairing flow SHALL generate a fresh channel id and a fresh symmetric key,
render a scannable QR encoding the `companion-protocol` pairing payload in the
terminal, and persist the resulting pairing state. v1 SHALL support a single
paired device.

#### Scenario: Pairing produces a scannable code
- **WHEN** the user starts pairing
- **THEN** diting displays a QR encoding version, channel id, base64 key, and relay URL that a consumer can scan to attach

#### Scenario: Re-pairing replaces the prior device
- **WHEN** the user pairs a new device while one is already paired
- **THEN** a new channel id + key are generated and the prior pairing is superseded

### Requirement: Pairing state is persisted git-ignored with a public template
The pairing state (channel id, key, relay URL) SHALL be written to a local file
that is git-ignored, mirroring how `aps.yaml` is handled, and the repository
SHALL ship a public `*.example` template carrying no real secrets.

#### Scenario: Secret never enters version control
- **WHEN** pairing completes and the state file is written
- **THEN** the file path is covered by `.gitignore` and only the `*.example` template is tracked

### Requirement: The event sink taps the existing fan-out without altering it
The sink SHALL observe the same events the TUI already routes through
`events_ring.push` / `emit_*` / `_maybe_notify`, consuming the `event-log`
JSONL shape, and SHALL NOT change the existing event vocabulary, ordering, or
the behaviour of the EventRing, logger, or macOS notifier.

#### Scenario: Sink is additive
- **WHEN** companion forwarding is active
- **THEN** the TUI's on-screen events, the JSONL log, and macOS notifications behave exactly as they would without the sink

### Requirement: Push-worthiness reuses the watchdog gate
The sink SHALL decide which events are worth forwarding by first applying a
salience gate, then reusing the `_watchdog.py` severity thresholds and silence
window. The salience gate SHALL drop any event whose stamped `salience` tier is
below a configurable minimum (default `low`, so only `noise`-tier events such as
habitual arrivals and departures are suppressed); when an event carries no
`salience` field the gate is a no-op pass-through, so unpaired / pre-store push
behaviour is unchanged. After the salience gate, the existing rf_stir-confidence
threshold and the per-(type, target) silence window apply as before, so
low-signal, high-volume events (e.g. routine `ble_device_seen`) still coalesce.

#### Scenario: Habitual arrival is suppressed by salience
- **WHEN** a `ble_device_seen` stamped `salience` `noise` (a habitual device) is offered
- **THEN** it is not forwarded to the companion

#### Scenario: Missing salience does not suppress
- **WHEN** an otherwise push-worthy event carries no `salience` field
- **THEN** the salience gate passes it through to the existing watchdog gates unchanged

#### Scenario: Silenced category is suppressed
- **WHEN** an event arrives within the watchdog silence window for its category
- **THEN** it is coalesced or suppressed rather than producing a separate push

### Requirement: Forwarded events are sealed under the paired key
Before transmission, the sink SHALL serialise the event to its `event-log`
JSONL object and seal it with secretbox under the paired channel key, producing
a `companion-protocol` envelope with the next monotonic sequence number. The
plaintext SHALL never leave the process unencrypted. The sink SHALL strip
desktop-local-only fields — those not part of the `companion-protocol` event
vocabulary, currently `familiarity` and `salience` — from the payload before
sealing, so the wire stays within the validated protocol schema and a strict
consumer does not reject the event. (Carrying these across the wire is a
deferred, version-coordinated change.)

#### Scenario: Egress is always ciphertext
- **WHEN** a push-worthy event is forwarded
- **THEN** the bytes sent to the relay are a sealed envelope, never the JSONL plaintext

#### Scenario: Local-only fields do not cross the wire
- **WHEN** a seen event carrying `familiarity` and `salience` fields is forwarded
- **THEN** the sealed envelope's plaintext omits both, leaving only `companion-protocol` vocabulary fields so the mobile consumer accepts it

### Requirement: The relay client queues offline and flushes on reconnect
The sink SHALL post envelopes to the relay and, when the relay is unreachable
(Mac offline), SHALL enqueue them locally and flush in sequence order once
connectivity returns, preserving ordering and not losing events within the
queue's bounded capacity. A single flush SHALL send at most a bounded batch of
envelopes so the per-call blocking time is bounded by the batch size rather than
the backlog depth; the periodic flush driver SHALL keep draining successive
batches while events remain queued, so a large backlog drains incrementally
across cycles rather than in one all-or-nothing burst. Bounding the batch SHALL
NOT change ordering, the bounded-queue drop-oldest behavior, or the
sustained-failure (`relay unreachable`) accounting.

#### Scenario: Offline events flush in order
- **WHEN** the Mac loses connectivity, several push-worthy events occur, and connectivity later returns
- **THEN** the queued envelopes are delivered to the relay in ascending sequence order

#### Scenario: Bounded queue reports drops honestly
- **WHEN** the offline queue reaches capacity before reconnecting
- **THEN** the overflow is dropped with a recorded, user-visible indication rather than silently lost

#### Scenario: A single flush is bounded by the batch size
- **WHEN** more envelopes are queued than the configured flush batch and one flush runs with that batch limit
- **THEN** it sends at most the batch's worth of envelopes, in ascending sequence order, and leaves the remainder queued for the next flush

#### Scenario: A large backlog drains across successive periodic flushes
- **WHEN** a backlog larger than one batch is queued and the relay is reachable
- **THEN** repeated periodic flushes drain the backlog to empty across multiple cycles, each cycle sending at most one batch, with no events lost or reordered

### Requirement: The companion surface is explicit and discoverable
diting SHALL expose companion control via a `--companion` CLI surface and/or a
TUI toggle, reusing `--notify` semantics where sensible, and SHALL surface
current pairing and connectivity state (paired / not paired, relay reachable /
queued).

The TUI subtitle chip SHALL distinguish a transiently-queued backlog from a
sustained delivery failure: when several consecutive flush attempts deliver
nothing (threshold: 3 — about 9 s at the periodic flush interval), the queued
chip SHALL carry a `relay unreachable` annotation. The first successful send
SHALL clear the annotation. A flush against an empty queue SHALL NOT count
toward the threshold either way.

#### Scenario: Status is observable
- **WHEN** the user inspects the companion surface
- **THEN** it reports whether a device is paired and whether the relay is currently reachable or events are queued

#### Scenario: Pairing from inside the TUI
- **WHEN** the user presses the companion key in the running TUI
- **THEN** a modal renders the pairing QR (generating a pairing if none exists yet), and forwarding begins on the running app without a restart

#### Scenario: Sustained flush failure names itself
- **WHEN** events are queued and 3 consecutive flush attempts deliver nothing
- **THEN** the subtitle chip renders the queued count with a `relay unreachable` annotation

#### Scenario: A transient blip does not flash the warning
- **WHEN** a single flush attempt fails and the next one delivers
- **THEN** the chip shows the plain queued count throughout, and never the unreachable annotation

#### Scenario: Recovery clears the annotation
- **WHEN** the unreachable annotation is showing and a flush then delivers at least one envelope
- **THEN** the annotation is dropped on the next chip render

### Requirement: Insight + threat events SHALL be forwarded, salience-gated
The companion sink SHALL forward `insight` events (including the `critical`
threat tier) rather than treating them as desktop-local. Forwarding SHALL ride
the existing salience gate: with the default minimum (`low`), `info`-severity
insights (salience `low`) are dropped while `note` / `warn` / `critical`
(salience `notable` / `high`) forward. The per-(type, target) silence window
SHALL key an insight on its `code`, so distinct insight codes debounce
independently. The existing local-only field strip (`familiarity`, `salience`)
SHALL still apply to insight payloads before sealing.

#### Scenario: A threat is forwarded
- **WHEN** a `critical` `insight` (e.g. `evil_twin`) is offered to the sink while paired
- **THEN** it is sealed and enqueued (its salience `high` clears the gate)

#### Scenario: An info insight is not forwarded
- **WHEN** an `info` `insight` (salience `low`) is offered and the minimum salience is the default
- **THEN** the sink does not forward it

#### Scenario: Distinct insight codes are not coalesced together
- **WHEN** two insights with different `code`s are offered within one silence window
- **THEN** both forward (the window is keyed per code)

### Requirement: The local-only strip SHALL include the security cipher
The sink's local-only field strip SHALL include `security` (alongside
`familiarity` and `salience`), so the connection cipher stamped on associated
`link_state` events never crosses the companion wire while remaining available
to the desktop threat engine and the JSONL log.

#### Scenario: security is stripped before sealing
- **WHEN** an associated `link_state` carrying a `security` field is forwarded
- **THEN** the sealed envelope's plaintext omits `security`, leaving only `companion-protocol` `link_state` vocabulary fields

### Requirement: The relay SHALL expose a count-only channel presence endpoint
The relay SHALL track, per channel, the set of distinct recently-active
pullers and expose the count via `GET /v1/channel/{id}/presence`,
authenticated with the same channel bearer token as the other channel
endpoints. The authenticated phone pull (`GET /v1/channel/{id}`) — the
existing heartbeat — SHALL upsert a presence entry keyed by an opaque,
per-channel, non-reversible hash of the connection (never a stored
device identity), with a fixed TTL of at least twice the mobile pull
cadence. The presence endpoint SHALL return `{active, ttl_s, as_of}` —
the count of pullers seen within the TTL window, the window width, and
a timestamp — and nothing identifying. It SHALL be read-only (it SHALL
NOT itself register a puller, so a desktop polling it never inflates the
count), idempotent, and SHALL reject a bad/absent token exactly as the
other channel reads do.

#### Scenario: A pull registers presence
- **WHEN** a phone performs an authenticated `GET /v1/channel/{id}` and the desktop then `GET /v1/channel/{id}/presence`
- **THEN** the presence response reports `active` ≥ 1 with `ttl_s` and `as_of`, and no device identity

#### Scenario: Presence decays after the TTL
- **WHEN** no pull occurs within the TTL window
- **THEN** the presence count returns to 0

#### Scenario: Repeat pulls from one puller do not inflate the count
- **WHEN** the same puller pulls several times within the window
- **THEN** it counts once, not once per pull

#### Scenario: Polling presence does not register a puller
- **WHEN** only `GET /v1/channel/{id}/presence` is called (no `/pull`)
- **THEN** `active` stays 0 — the presence read never counts itself

#### Scenario: Presence requires the channel token
- **WHEN** `GET /v1/channel/{id}/presence` is called with a wrong or absent bearer token
- **THEN** the relay responds 403 / 401 as the other channel reads do, with no count

### Requirement: The pairing screen SHALL show a connected-count line
The desktop pairing screen SHALL poll the relay presence endpoint while
open and render one connected-count line under the QR, above the key
hints, in the mono face used for diting data. Zero SHALL be a plainly
shown state, never hidden; an error or timeout SHALL show an explicit
"can't confirm" state rather than a stale or fabricated number. The
states (connected count / zero / error) SHALL carry distinguishing
colour and SHALL be available in both English and Chinese. The relative
age of the count SHALL track the endpoint's `as_of`.

#### Scenario: Phones connected
- **WHEN** the presence endpoint reports `active` ≥ 1 while the pairing screen is open
- **THEN** the screen shows a connected-count line (e.g. `N devices connected` / `N 台设备已连接`) with its relative age

#### Scenario: No phones connected
- **WHEN** the presence endpoint reports `active` = 0
- **THEN** the screen shows an explicit zero state (`No devices connected` / `暂无设备连接`), not a hidden or blank line

#### Scenario: Presence unavailable
- **WHEN** the presence poll errors or times out
- **THEN** the screen shows a "can't confirm" state (`Can't confirm connections` / `无法确认连接数`), never a stale or guessed number

### Requirement: The desktop SHALL poll for and execute sealed camera commands when camera capture is enabled
The capture daemon SHALL run an inbound command-poll loop — when the camera
capability is enabled and the desktop is paired — as a peer of the outbound flush
loop, tracked for bounded teardown alongside the other consumer tasks. The loop
SHALL drain the relay command route, open the channel key to read each sealed
command, and drive a snapshot session: on `camera.start` it SHALL capture one
frame per configured interval via the macOS helper, seal each frame as a `media`
message, and POST it to the media route; it SHALL refresh session liveness on
each `camera.keepalive`; and it SHALL end the session on `camera.stop` or when
the liveness timeout lapses. Expired or replayed `cmd_id`s SHALL be ignored. When
the capability is off or the desktop is unpaired, the loop SHALL NOT run and the
command route SHALL NOT be contacted.

#### Scenario: Command loop runs only when enabled and paired
- **WHEN** the daemon starts with the camera capability enabled and a valid pairing
- **THEN** it spawns the command-poll loop alongside the flush loop and tears it down cleanly on shutdown

#### Scenario: Start drives a sealed frame session
- **WHEN** a valid `camera.start` is drained from the command route
- **THEN** the desktop captures frames at the configured cadence, seals each as a `media` message, and POSTs them to the media route until the session ends

#### Scenario: Liveness timeout stops an abandoned session
- **WHEN** a session is open and no `camera.keepalive` or `camera.stop` arrives within the liveness timeout
- **THEN** the desktop stops capturing and emits the session-stop audit event

### Requirement: Camera capture SHALL be a distinct opt-in from event forwarding
The camera capability SHALL be gated by its own persisted flag, separate from the
event-forwarding opt-in, and off by default. It SHALL be toggled by a
`diting companion camera on|off` surface, where `on` performs a foreground test
capture to resolve the macOS camera grant before marking the capability enabled,
and `off` disables it so the command-poll loop stops on its next tick. The camera
gate SHALL compose with — not replace — the existing pairing and
forwarding-opt-in gates, so enabling the camera on an unpaired or
forwarding-disabled daemon SHALL still leave the loop inert until pairing exists.

#### Scenario: Camera flag is independent of forwarding
- **WHEN** event forwarding is enabled but the camera flag is off
- **THEN** events sync normally and no camera command polling occurs

#### Scenario: Enable resolves the grant in the foreground
- **WHEN** the operator runs `diting companion camera on`
- **THEN** a foreground test capture runs and the capability is enabled only if the camera grant resolves to authorized, otherwise it reports the denial and stays off

#### Scenario: Disable halts polling
- **WHEN** the operator runs `diting companion camera off` while the daemon is running
- **THEN** the command-poll loop stops contacting the command route on its next tick

### Requirement: Companion state SHALL default to `~/.config/diting/` with CWD fallback, `0600` atomic writes, and a split sequence cursor
When `DITING_COMPANION_STATE` is unset, `default_state_path()` SHALL resolve to `~/.config/diting/diting-companion.json` (respecting `DITING_CONFIG_DIR` / `XDG_CONFIG_HOME`), falling back to an existing `./diting-companion.json` in the current working directory only if the config-dir file does not exist yet. Saving `PairingState` SHALL create the parent directory with mode `0700` and atomically write the JSON file with mode `0600`.

The monotonic event sequence (`last_seq`) SHALL persist to a dedicated channel-scoped sibling cursor file (`<state>.seq`, mode `0600`, lock-serialized) rather than rewriting `diting-companion.json` on `next_seq()`, so concurrent processes (e.g. a running monitor calling `next_seq()` while `diting companion camera on` writes `camera_enabled: true`) SHALL NOT overwrite each other's config changes. `load_state()` SHALL read the effective `last_seq` as the maximum of the JSON value and matching-channel `.seq` cursor, and `clear_state()` SHALL remove both the state file and cursor file.

#### Scenario: Fresh pairing writes to `~/.config/diting/` without polluting CWD
- **WHEN** `DITING_COMPANION_STATE` is unset and neither `~/.config/diting/diting-companion.json` nor `./diting-companion.json` exists
- **THEN** `default_state_path()` resolves to `~/.config/diting/diting-companion.json` and `save()` writes it atomically with `0600` permissions inside a `0700` directory

#### Scenario: Existing CWD pairing state continues working via fallback
- **WHEN** `DITING_COMPANION_STATE` is unset, `~/.config/diting/diting-companion.json` does not exist, and `./diting-companion.json` exists
- **THEN** `default_state_path()` resolves to `./diting-companion.json`

#### Scenario: `next_seq()` does not clobber concurrent `camera_enabled` edits
- **WHEN** process A holds a loaded `PairingState(camera_enabled=False)`, process B sets `camera_enabled=True` and saves `diting-companion.json`, and process A subsequently calls `next_seq()`
- **THEN** reloading `diting-companion.json` preserves BOTH `camera_enabled=True` AND the incremented `last_seq`

### Requirement: Companion push privacy SHALL default to opaque content-free doorbells with an opt-in summary toggle
The desktop companion sink SHALL honour `DITING_COMPANION_PUSH_PRIVACY` (`opaque` or `summary`, defaulting to `opaque`). Under `opaque`, the sink SHALL omit cleartext event summaries (`push.body`) and send only the coarse category doorbell (`link`, `ble`, `lan`, `bonjour`, `env`, `insight`) so no SSID, BSSID, IP, or device name transits the relay or APNs in cleartext. Under `summary`, the sink MAY attach a concise localised `push.body` sibling alongside the encrypted envelope.

#### Scenario: Default opaque mode omits cleartext summary
- **WHEN** `DITING_COMPANION_PUSH_PRIVACY` is unset or set to `opaque` and a push-worthy event is offered
- **THEN** the queued relay payload includes only the coarse category and omits `push.body`

#### Scenario: Summary mode attaches localized push body
- **WHEN** `DITING_COMPANION_PUSH_PRIVACY=summary` and a push-worthy event is offered
- **THEN** the queued relay payload includes the localized `push.body` sibling alongside the sealed envelope

### Requirement: Relay client queue SHALL be thread-safe, resilient to poison-pill 4xx envelopes, and delete remote channels on unpair or re-pair
`RelayClient` SHALL serialize queue and failure-counter mutations with a lock. When the relay rejects an envelope with a permanent client error (`400`, `404`, `413`, `422`), `RelayClient.flush()` SHALL drop the poison-pill envelope, increment the dropped counter, and continue draining subsequent envelopes rather than head-of-line blocking the queue; retryable errors (`0`, `401`, `403`, `408`, `429`, `5xx`) SHALL preserve order and retry later. Desktop `unpair` and `re-pair` flows (CLI and TUI) SHALL make a best-effort `DELETE /v1/channel/{id}` request to purge the old channel and its APNs token on the relay before removing or replacing local pairing state.

#### Scenario: Permanent 400 envelope is dropped without blocking later envelopes
- **WHEN** the head envelope returns HTTP `400` and the next envelope returns HTTP `200`
- **THEN** the bad envelope is dropped (`dropped == 1`) and the subsequent valid envelope is delivered

#### Scenario: Unpair issues best-effort relay channel deletion
- **WHEN** the user runs `diting companion unpair` or unpairs from the TUI while paired
- **THEN** desktop sends a best-effort `DELETE /v1/channel/{id}` before clearing local pairing state

### Requirement: Relay SHALL enforce size limits, APNs token validation, idempotent push deduplication, atomic queue drains, and scheduled expiry cleanup
The companion relay SHALL reject oversized JSON bodies with HTTP `413` (64 KiB for event/command/APNs routes, 512 KiB for `/media`), accept `"insight"` as a valid push category, validate APNs device tokens as 64–200 hex characters before storing them, clear stored APNs tokens on APNs `410` or `400 BadDeviceToken`/`DeviceTokenNotForTopic`, skip APNs dispatch when an idempotent `POST` retry inserts zero rows (`meta.changes == 0`), drain `/command` and `/media` queues atomically in a single SQL `DELETE ... RETURNING` statement, and prune expired rows across all tables via a scheduled Cloudflare Cron trigger.

#### Scenario: Oversized payload is rejected with 413
- **WHEN** a client POSTs a body exceeding the route's byte cap
- **THEN** the relay responds with HTTP `413` and stores nothing

#### Scenario: Invalid APNs token is rejected with 400
- **WHEN** a client registers a non-hex or path-traversal APNs token
- **THEN** the relay responds with HTTP `400` and leaves `apns_token` unchanged

#### Scenario: Idempotent event retry does not send a duplicate APNs push
- **WHEN** the same `(channel, seq)` envelope is POSTed twice while an APNs token is registered
- **THEN** only the first insert triggers an APNs push

### Requirement: Companion bridge SHALL apply mobile feedback commands and silently publish throttled LAN snapshots
When paired with a `FamiliarityStore`, the desktop command poller SHALL apply replay-safe (`cmd_id` + non-expired `exp`) `familiarity.trust` and `alert.mute` commands to `FamiliarityStore`, and SHALL silently publish throttled `lan_snapshot` payloads to the paired phone without triggering APNs notifications.

#### Scenario: Phone trust command silences future newcomer alerts
- **WHEN** the desktop drains a valid `familiarity.trust` command for `ble:0157a1b2c3d4`
- **THEN** `FamiliarityStore` marks the key trusted, flushes to disk, and subsequent sightings classify as `habitual`

#### Scenario: Phone mute command suppresses matching pushes
- **WHEN** the desktop drains a valid `alert.mute` command for `rf_stir` with `duration_s: 3600`
- **THEN** `PushPolicy.should_push()` returns `False` for `rf_stir` payloads during the mute window

### Requirement: Relay SHALL provide per-channel Durable Object WebSockets, multi-device APNs with mutable-content, and custom domain routing
The companion relay SHALL expose an authenticated WebSocket endpoint (`GET /v1/channel/:id/ws?role=desktop|mobile`) backed by a per-channel SQLite Durable Object (`ChannelHub`) using Hibernatable WebSockets so newly stored sealed events, commands, and media frames fan out in real time while preserving D1 persistence and HTTP polling fallback. The relay SHALL persist multiple APNs device tokens per channel in `push_devices`, fan out notifications to all active devices, prune stale tokens individually, and emit `mutable-content: 1` (plus `interruption-level: "time-sensitive"` for `insight`/critical alerts and optional `seq` hint) so iOS Notification Service Extensions can decrypt notifications locally. Production routing SHALL serve custom domain `diting-relay.ccy.dev` while retaining `workers_dev` compatibility.

#### Scenario: Stored event fans out over WebSocket and to multiple APNs devices
- **WHEN** two mobile devices register APNs tokens on a channel, a mobile socket connects to `/v1/channel/:id/ws?role=mobile`, and the desktop POSTs a new sealed event
- **THEN** the WebSocket receives the sealed `event` frame immediately and both registered APNs tokens receive a `mutable-content: 1` push payload

#### Scenario: Desktop command loop wakes immediately on WebSocket command notification
- **WHEN** the desktop companion holds a WSS connection to `/v1/channel/:id/ws?role=desktop` and a mobile peer POSTs a sealed command
- **THEN** the Durable Object forwards a `command` frame to the desktop socket so the desktop drains the command immediately instead of waiting for the next poll tick, and gracefully falls back to HTTP polling when WSS is unavailable

### Requirement: Routine discovery and warmup events sync silently without APNs banners
The desktop companion sink SHALL classify routine discovery chatter (`bonjour_service_seen`, `ble_device_seen`, `lan_host_dhcp_rotation`, `roam`, `network_change`), startup warmup arrivals (`at_launch: true`), `low`-salience `lan_host_seen` arrivals, and `lan_host_seen` arrivals occurring during the post-`network_change` warmup window as silent-sync events. Silent-sync events SHALL still be sealed, stored in the relay, and delivered over live WebSockets with `X-Diting-Silent: 1`, but SHALL NOT trigger audible APNs doorbell notifications. Security `insight` events, confidence-gated `rf_stir`, `loss_burst`, `latency_spike`, `link_state`, and post-warmup unfamiliar `lan_host_seen` events SHALL continue to trigger audible APNs notifications.

#### Scenario: Bonjour discovery syncs silently
- **WHEN** a `bonjour_service_seen` event passes `PushPolicy` and is offered to `CompanionSink`
- **THEN** the envelope is sealed and queued with `X-Diting-Silent: 1` and no audible APNs doorbell is fired

#### Scenario: At-launch and post-network-change LAN arrivals sync silently
- **WHEN** a `lan_host_seen` event arrives with `at_launch: true` or within 30 seconds after a `network_change` event
- **THEN** the envelope is queued as silent sync (`X-Diting-Silent: 1`) rather than firing an audible APNs banner

#### Scenario: Security insight remains audible
- **WHEN** a `warn` or `critical` `insight` event is offered to `CompanionSink`
- **THEN** it is queued as an audible push with category `insight` and without `X-Diting-Silent: 1`

### Requirement: Relay supports APNs collapse IDs and bounded pull limits
The companion relay SHALL attach an `apns-collapse-id` header scoped to the coarse category (`diting-<category>`) on non-`insight` APNs pushes so rapid bursts coalesce on the lock screen, while omitting `apns-collapse-id` on `insight` pushes so distinct security alerts remain individually visible. The relay's `GET /v1/channel/:id` pull endpoint SHALL accept an optional `?limit=<N>` query parameter clamped to `[1, MAX_PULL]` so memory-constrained clients such as iOS Notification Service Extensions can fetch a bounded envelope slice.

#### Scenario: Non-insight push carries category collapse ID
- **WHEN** the relay dispatches an APNs push for category `link`
- **THEN** the APNs HTTP request includes header `apns-collapse-id: diting-link`

#### Scenario: Insight push does not collapse distinct alerts
- **WHEN** the relay dispatches an APNs push for category `insight`
- **THEN** the APNs HTTP request omits `apns-collapse-id`

#### Scenario: Pull endpoint honours bounded limit query parameter
- **WHEN** a client requests `GET /v1/channel/:id?since=0&limit=2` against a channel with 5 envelopes
- **THEN** the relay returns only the first 2 envelopes in ascending sequence order with `cursor` equal to the 2nd sequence number

### Requirement: Companion CLI SHALL recover from corrupt state files and TUI subtitle SHALL reflect unpair
`diting companion pair` and `diting companion unpair` SHALL catch malformed or unreadable `diting-companion.json` state files, log a warning to stderr, and proceed to overwrite or remove the corrupt file instead of crashing. `subtitle_chip(sink)` SHALL check `_sink_unpaired(sink)` first and return `t("companion: unpaired")` after a remote or external unpair.

#### Scenario: Corrupt companion state does not block pair or unpair
- **WHEN** `diting-companion.json` contains invalid JSON or a non-object payload
- **THEN** `diting companion unpair` removes it cleanly and `diting companion pair` overwrites it cleanly after warning on stderr

#### Scenario: Unpaired sink updates TUI subtitle chip
- **WHEN** a companion sink has been unpaired remotely or on disk
- **THEN** `subtitle_chip(sink)` returns `t("companion: unpaired")` instead of `t("companion: on")`

### Requirement: `companion status` and `companion camera` SHALL fail cleanly on corrupt state files
When `diting-companion.json` is malformed or unreadable, `diting companion status` and `diting companion camera` SHALL emit a clear error message (or structured JSON error under `--json`) pointing the user to `diting companion pair` or `unpair` and exit with code 1 instead of raising an unhandled exception.

#### Scenario: Corrupt companion state in status/camera exits 1 cleanly
- **WHEN** `diting-companion.json` contains invalid JSON and the user runs `diting companion status --json` or `diting companion camera status --json`
- **THEN** the command emits a structured JSON error on stderr and exits with code 1

### Requirement: `CompanionScreen` SHALL honor `--no-companion` (`DITING_COMPANION=0`) for relay egress and handle naive presence timestamps safely
When `DITING_COMPANION=0` is set, `CompanionScreen` SHALL NOT issue remote relay requests (`delete_remote_channel` on re-pair/unpair or remote camera activation). `_presence_age_text()` SHALL treat naive ISO timestamps as UTC instead of raising `TypeError`.

#### Scenario: CompanionScreen under --no-companion sends zero remote relay calls
- **WHEN** `DITING_COMPANION=0` and `CompanionScreen` runs `action_repair()`, `action_unpair()`, or `action_toggle_camera()`
- **THEN** no remote relay requests are issued

#### Scenario: Naive ISO presence timestamp does not crash
- **WHEN** `_presence_age_text("2026-06-01T12:00:00", now)` is called with a tz-aware `now`
- **THEN** it returns a formatted relative age string without raising `TypeError`

### Requirement: Relay SHALL enforce atomic revocation, streaming body limits, bounded push devices, and safe WebSocket lifecycle
The companion relay SHALL prevent revoked-channel resurrection via an atomic `INSERT ... WHERE NOT EXISTS (SELECT 1 FROM revoked_channels ...)` in `authorizeOrBind()`, reject revoked channels in `authorizeExisting()` and `ChannelHub` (persisting `"revoked"` in DO storage during `closeAll()`), and batch `handleUnpair()` deletions alongside the revocation tombstone. `readJsonWithLimit()` SHALL stream request body chunks and abort immediately with `413` upon exceeding `maxBytes` without buffering unbounded payloads. `push_devices` SHALL lowercase-normalize tokens and cap stored devices to at most 16 per channel. `ChannelHub.webSocketClose()` SHALL sanitize close codes to RFC 6455 valid values (`1000` or `3000-4999`). Envelope `seq` and pull cursors SHALL require `Number.isSafeInteger`; `handleStore()` SHALL overwrite expired `(channel, seq)` rows on conflict; `buildPushPayload()` SHALL truncate by Unicode code points; `bearer()` SHALL reject whitespace-only tokens; `route()` SHALL cap `channelId` length to 128 characters; and D1 migrations SHALL index `presence(last_seen)`, `push_devices(updated)`, and `envelopes(channel, expiry)`.

#### Scenario: Revoked channel cannot be resurrected by late writes or WS upgrades
- **WHEN** a channel is unpaired via `DELETE /v1/channel/<id>`
- **THEN** subsequent `POST`, `GET`, and `WS` upgrade attempts return `403` and `ChannelHub` rejects upgrades/messages on the revoked hub

#### Scenario: Streaming body cap rejects oversized chunked payloads without buffering
- **WHEN** a chunked request without `Content-Length` streams more than `maxBytes`
- **THEN** `readJsonWithLimit()` cancels the reader and returns `413`

#### Scenario: Push devices are lowercased and capped per channel
- **WHEN** more than 16 APNs tokens (or mixed-case duplicates) are registered for one channel
- **THEN** case-duplicate tokens collapse to one lowercase row and at most 16 devices are retained

### Requirement: Companion client and WebSocket teardown SHALL preserve channel identity and enforce bounded close timeouts
`RelayClient` and `CompanionSink` SHALL expose the active `channel` identifier via a public `.channel` property so headless and daemon runtimes never mistake an already-paired sink for `None` on startup. `ws_client.run_ws_session` SHALL bound `StreamWriter.wait_closed()` with a finite timeout (`<= 2.0 s`), and `command_poll_loop` / `CaptureEngine.reconcile_companion` SHALL bound task cancellation awaits so a half-open TLS socket cannot deadlock status publishing or stop `CameraSessionDriver` from polling remote camera and control commands. `_helper.CamStream.frames()` SHALL exit cleanly without raising when `CamStream.close()` closes the underlying pipe on session stop.

#### Scenario: Paired daemon boot does not trigger spurious companion teardown or hang on slow TLS close
- **WHEN** `diting daemon` starts with an existing `diting-companion.json` pairing and a WebSocket stream whose `wait_closed()` blocks indefinitely
- **THEN** `CaptureEngine._companion_channel` matches the paired channel at startup without spurious teardown, and explicit reconciliation / shutdown completes within 2.5 seconds without blocking `_status_publisher` or `CameraSessionDriver`

### Requirement: Standalone TUI Desktop Status Forwards Live Gateway and WAN RTT

When `DitingApp` owns companion forwarding (`_daemon_active == False`), `_maybe_offer_tui_desktop_status` SHALL populate `gateway_rtt_ms` and `wan_rtt_ms` from `LatencyAggregate.rtt_ms`.

#### Scenario: Populated LatencyAggregate forwards RTT in standalone TUI mode

- **WHEN** `DitingApp` runs paired without an active `diting daemon` and `_latency_gw_agg` / `_latency_wan_agg` hold non-null `rtt_ms` values
- **THEN** the emitted `desktop_status` payload carries those numeric `gateway_rtt_ms` and `wan_rtt_ms` values rather than `None`
