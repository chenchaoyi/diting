# companion-protocol Specification

## Purpose
Canonical versioned wire contract for desktop-to-mobile companion sync, including pairing URIs, E2E-encrypted envelopes, event/command/media schemas, golden fixtures, and manifest hashes.

## Requirements

### Requirement: Protocol is versioned and back-compatible
The protocol SHALL carry an explicit integer major version in the pairing
payload and in every relay request path. The current version SHALL be `v4`, and
the supported set SHALL be `{1, 2, 3, 4}`. A peer SHALL tolerate an envelope or
pairing payload stamped with a version it recognises, and SHALL refuse — with a
clear, non-crashing error — a version it does not recognise. A newer producer
SHALL NOT change the meaning of an existing field of an earlier version;
additive fields only, mirroring the macOS-helper schema rule. Both the desktop
and the relay SHALL share the same supported-version set; a divergence (e.g. the
relay accepting a narrower set than the desktop emits) SHALL be treated as a bug
and covered by a regression test.

#### Scenario: Consumer receives a known version
- **WHEN** a consumer pulls an envelope stamped `v1` and the consumer supports `v1`
- **THEN** it decrypts and processes the envelope normally

#### Scenario: Consumer receives an unknown future version
- **WHEN** a consumer supporting only `{1,2,3,4}` encounters a payload stamped `v5`
- **THEN** it abstains from processing that payload and surfaces a "newer protocol" notice without crashing or dropping its cursor

#### Scenario: Relay and desktop agree on the supported set
- **WHEN** the desktop emits an envelope at the current protocol version
- **THEN** the relay accepts it (the relay's supported-version set includes every version the desktop can emit), verified by a test that fails on drift

### Requirement: Event payload reuses the pinned JSONL schema
The plaintext inside an envelope SHALL be exactly one diting event object as
defined by the `events` / `event-log` JSONL line schema — English keys,
local-TZ ISO-8601 timestamps with offset, `None`-valued fields omitted, empty
tuples serialised as `[]`. This capability SHALL NOT introduce an alternate
event vocabulary, field renaming, or re-typing.

#### Scenario: Round-trip preserves the event object
- **WHEN** a producer seals a `ble_device_seen` event and a consumer opens it
- **THEN** the recovered object is byte-equivalent to the JSONL line the `event-log` writer would have produced for that event

#### Scenario: Unknown event type is preserved, not dropped
- **WHEN** a consumer opens an envelope whose event `type` it does not yet render
- **THEN** it retains the raw object (for the report file and forward compatibility) rather than discarding it

### Requirement: Envelope seals each event with authenticated encryption
Each relayed item SHALL be an envelope carrying: protocol version, channel id,
a monotonically increasing per-channel sequence number, a producer timestamp,
a nonce, and a ciphertext. The ciphertext SHALL be the event plaintext sealed
with libsodium secretbox (XSalsa20-Poly1305) under the channel's pre-shared
symmetric key. The relay and APNs SHALL never receive the plaintext or the key.

#### Scenario: Tampered ciphertext is rejected
- **WHEN** a consumer opens an envelope whose ciphertext or nonce has been altered in transit
- **THEN** secretbox authentication fails and the consumer discards that envelope without surfacing fabricated event data

#### Scenario: Wrong key cannot decrypt
- **WHEN** a relay operator or LAN peer obtains stored envelopes without the channel key
- **THEN** no plaintext event field (BSSID, SSID, device name, IP) is recoverable from the stored bytes

### Requirement: Cursor gives ordered, gap-evident, at-least-once delivery
Per channel, sequence numbers SHALL be strictly increasing with no producer
reuse. A consumer SHALL request items strictly after a cursor and SHALL be able
to detect a gap (missing sequence) so it can report incomplete history rather
than silently presenting a partial timeline.

#### Scenario: Incremental pull returns only new items
- **WHEN** a consumer holding cursor N requests items since N
- **THEN** the relay returns items with sequence > N in ascending order

#### Scenario: Gap is observable
- **WHEN** a consumer receives sequences [5, 7] after holding cursor 4
- **THEN** it can detect that sequence 6 is missing and mark the timeline as having a gap

### Requirement: Pairing payload is self-contained and transferred out-of-band
The pairing QR payload SHALL contain everything a consumer needs to attach to a
channel: protocol version, channel id, the base64 symmetric key, and the relay
base URL. It MAY contain a relay TLS fingerprint for pinning. The symmetric key
SHALL travel only inside this payload and SHALL NOT be transmitted to the relay
or any server.

#### Scenario: Fresh pairing attaches a consumer
- **WHEN** a consumer scans a well-formed pairing payload
- **THEN** it can immediately authenticate to the channel and decrypt that channel's envelopes

#### Scenario: Malformed pairing payload is refused
- **WHEN** a consumer scans a payload missing the key or relay URL
- **THEN** it reports an invalid-pairing error and stores nothing

### Requirement: Relay exposes a blind store-and-forward HTTP API
The relay SHALL accept `POST /v1/channel/{id}` carrying a ciphertext envelope
and SHALL serve `GET /v1/channel/{id}?since={cursor}` returning that channel's
envelopes in ascending sequence order after the cursor. In addition to this
durable event path, the relay SHALL expose two ephemeral routes for the remote
control/media plane:
- a phone→desktop command queue: `POST /v1/channel/{id}/command` (enqueue a
  sealed command) and `GET /v1/channel/{id}/command?since={cursor}` (desktop
  drains it);
- a desktop→phone media queue: `POST /v1/channel/{id}/media` (push a sealed
  frame) and `GET /v1/channel/{id}/media` (phone pulls).
The command and media queues SHALL use a short TTL and delete-on-delivery
semantics (they are not durable history) and SHALL have their own low per-pull
cap, kept off the durable events store. Stored durable items SHALL expire after a
bounded TTL. All requests SHALL be authenticated per channel. The relay SHALL
store and return ciphertext + routing metadata only and SHALL be incapable of
reading event, command, or frame plaintext. Because both peers authenticate with
the same channel credential, the relay SHALL NOT be relied on to distinguish
which peer is which; message direction is a route convention, not an
authenticated property.

#### Scenario: Store then forward
- **WHEN** a producer POSTs an envelope and a consumer later GETs since an earlier cursor
- **THEN** the consumer receives that envelope in sequence order

#### Scenario: Expired items drop out
- **WHEN** an envelope older than the configured TTL is requested
- **THEN** the relay no longer returns it, and the consumer treats it as an unrecoverable gap rather than an error

#### Scenario: Unauthorized channel access is refused
- **WHEN** a request omits or presents wrong channel credentials
- **THEN** the relay returns an auth error and reveals no stored bytes

#### Scenario: Media is pull-then-delete and bounded
- **WHEN** the phone GETs the media queue and receives frames
- **THEN** those frames are removed from the queue after delivery, a single pull returns no more than the media cap, and unpulled frames expire under the short media TTL

### Requirement: Machine-readable contract artifacts are canonical here
This repository SHALL hold the authoritative JSON Schema for the envelope, for
each event type, and for each non-event sealed message class (the `command` and
`media` plaintext payloads), plus a set of golden fixture lines exercising every
event type, every message class, and edge cases (omitted `None`, empty `[]`, CJK
strings, a sealed media frame). Downstream consumers SHALL vendor these artifacts
and run a conformance test against them; the artifacts SHALL carry a
version/hash so a vendored copy that drifts is detectable, and `manifest.json`
SHALL record the current `protocol_version`.

#### Scenario: Conformance fixtures cover every event type
- **WHEN** the fixture set is validated
- **THEN** it contains at least one golden line per event type defined in `events` and one per non-event message class (`command`, `media`), and each validates against its JSON Schema

#### Scenario: Drift is detectable
- **WHEN** a consumer's vendored copy of the artifacts differs from the canonical version/hash
- **THEN** the consumer's drift check fails rather than silently running against a stale contract

### Requirement: APNs trigger carries the channel id plus an optional cleartext event summary
The APNs payload SHALL carry the channel id and MAY carry a coarse category and
a short, single-line, human-readable event summary in cleartext (e.g. "BLE
nearby: Magic Keyboard", "Roamed to AX51-E"). The summary is a low-sensitivity
convenience composed by the producer so the notification is useful at a glance;
the relay and APNs necessarily see it, which the user accepts by pairing. The
summary SHALL NOT carry the symmetric key or anything beyond the same event
fields the paired app already displays. The full, structured event SHALL
continue to travel only inside the E2E-encrypted envelope, which the relay and
APNs never read. A producer MAY omit the summary, in which case the push falls
back to a coarse "new {category} activity" trigger.

#### Scenario: Push names the event detail
- **WHEN** a producer triggers a push for a newly-seen BLE device named "Magic Keyboard"
- **THEN** the APNs alert body reads a one-line summary such as "BLE nearby: Magic Keyboard", composed by the producer and forwarded verbatim by the relay

#### Scenario: Summary is cleartext but the full event stays sealed
- **WHEN** the relay receives a POST whose body carries the sealed envelope plus a cleartext `push` summary sibling
- **THEN** the relay uses the summary for the APNs alert, strips it, and stores and later returns only the encrypted envelope — the summary is never persisted

#### Scenario: Summary is optional and back-compatible
- **WHEN** a producer POSTs a plain envelope with no `push` sibling
- **THEN** the relay accepts it and rings a coarse "new {category} activity" doorbell, as before

### Requirement: The insight event type SHALL be part of the wire vocabulary at v2
The `companion-protocol` event vocabulary SHALL include the `insight` event:
required `code` (string) and `severity` (enum `info` / `note` / `warn` /
`critical`), plus an optional `detail` object. `detail` SHALL be a nested JSON
object whose inner keys are not strictly validated (they vary by `code`), while
the envelope's top-level keys remain strict. Introducing this type bumps
`PROTOCOL_VERSION` to `2`; a build that understands v2 SHALL list both `1` and
`2` as supported. The vendored `event.schema.json` + golden fixtures regenerate
to include the type.

#### Scenario: An insight event validates
- **WHEN** an `insight` payload with `code`, `severity`, and a nested `detail` object is validated against the v2 schema
- **THEN** it is accepted, and unknown inner `detail` keys do not fail validation

#### Scenario: A strict v1 consumer rejects the unknown type
- **WHEN** a consumer that supports only v1 attempts to decode an `insight` event object
- **THEN** it does not render it as a known type (the type is gated behind v2)

### Requirement: Envelopes SHALL be stamped at the contained event's minimum version
Each envelope's protocol version SHALL be the minimum version that can decode
its event — every event type defined at v1 stays stamped `v1`, and only the
v2-introduced `insight` type is stamped `v2`. A consumer that supports only v1
SHALL therefore continue to accept every existing event (still `v1` envelopes)
and abstain only on the `v2` insight envelopes, rather than being blinded to all
traffic. A v2 consumer decodes both.

#### Scenario: Existing events stay v1 for old consumers
- **WHEN** a v2 producer seals a `ble_device_seen` and a v1-only consumer pulls it
- **THEN** the envelope is stamped `v1` and the consumer decodes it normally

#### Scenario: Insight envelopes are v2 and old consumers skip only those
- **WHEN** a v2 producer seals an `insight` and a v1-only consumer pulls it
- **THEN** the envelope is stamped `v2`, the consumer abstains on it without crashing or dropping its cursor, and continues processing the v1 envelopes around it

### Requirement: Command and media are sealed message classes parallel to events
The protocol SHALL define `command` and `media` as sealed message classes that
ride the existing envelope and the same authenticated-encryption seal as events,
but are NOT part of the event vocabulary: they SHALL NOT be produced by the event
logger, SHALL NOT enter the durable report, and SHALL NOT appear in the events
timeline. A `command` plaintext SHALL carry a command name (`camera.start` /
`camera.keepalive` / `camera.stop`), a unique `cmd_id`, and an `exp` expiry so a
replayed or stale command is rejected. A `media` plaintext SHALL carry the frame
format, pixel dimensions, an in-session frame sequence, and the base64 image
bytes. Both SHALL be stamped at protocol version 3.

#### Scenario: Command carries replay defence
- **WHEN** a `camera.start` command is received whose `cmd_id` was already seen, or whose `exp` is in the past
- **THEN** the desktop ignores it rather than opening a duplicate or stale session

#### Scenario: Media never touches the event log
- **WHEN** a `media` message is sealed, sent, and opened
- **THEN** it flows only over the media route and is never written to the event log, the durable report, or the events timeline

#### Scenario: Message classes seal like events
- **WHEN** a `command` or `media` plaintext is sealed under the channel key
- **THEN** it uses the same envelope shape and authenticated-encryption seal as an event, and a wrong key or tampered ciphertext fails closed

### Requirement: Cross-repo sync script and BLE decoder golden fixtures
The canonical protocol generator SHALL emit `fixtures/ble-decoder-fixtures.json` (hash-pinned in `manifest.json`) capturing canonical BLE advertisement inputs alongside expected `decode_all()` and `detect_advertisement()` outputs, and `scripts/sync_protocol.py` SHALL regenerate, sync protocol and shared BLE/OUI JSON assets into a sibling mobile checkout, and support `--check` drift detection.

#### Scenario: Regenerating and syncing into a mobile checkout
- **WHEN** a contributor runs `python3 scripts/sync_protocol.py --mobile-dir <path>`
- **THEN** the protocol artifacts (including `fixtures/ble-decoder-fixtures.json` and `manifest.json`) and shared BLE/OUI JSON tables are copied to `<path>` and `--check` exits 0 once synced

### Requirement: Companion protocol SHALL support additive mobile feedback commands and silent `lan_snapshot` events
`validate_command()` and `command.schema.json` SHALL accept `"familiarity.trust"` and `"alert.mute"` alongside `"camera.start"`, `"camera.keepalive"`, and `"camera.stop"`. `EVENT_SPEC` and `event.schema.json` SHALL accept `"lan_snapshot"` (`subnet`, `gateway_ip`, `hosts` array of host objects, optional `ssid`), and `coarse_category("lan_snapshot")` SHALL return `None` so it never triggers an APNs push.

#### Scenario: Feedback commands validate under v3 command schema
- **WHEN** a mobile client seals a command with `"cmd": "familiarity.trust"` or `"cmd": "alert.mute"`
- **THEN** `validate_command()` accepts it and `build_command_schema()` enumerates both verbs

#### Scenario: `lan_snapshot` validates and triggers no APNs doorbell
- **WHEN** the desktop emits a `lan_snapshot` event via `offer_silent()`
- **THEN** `validate_event()` accepts it and the relay envelope carries no APNs push category

### Requirement: Protocol v4 SHALL define silent telemetry events and bounded remote control commands
`companion-protocol` v4 SHALL add silent event types `desktop_status`,
`checkup_result`, and `command_ack` (stamped at `EVENT_MIN_VERSION = 4` and
excluded from APNs doorbell pushes) and SHALL add sealed control commands
`lan.refresh`, `lan.wol`, `device.alias`, `checkup.run`, and `lan.port_scan` to
`ALLOWED_COMMANDS`. `lan.wol` SHALL reject multicast, broadcast, zero, or
malformed MAC addresses fail-closed, and `lan.port_scan` SHALL reject any IP
outside the desktop's active private RFC1918 `/24` LAN subnet fail-closed.

#### Scenario: Desktop rejects remote port scan against public or foreign-subnet IP
- **WHEN** the desktop receives a `lan.port_scan` command targeting `8.8.8.8` or an IP outside its active `/24` LAN
- **THEN** the handler refuses execution without opening any sockets and emits a `command_ack` with `ok: false`

#### Scenario: Desktop rejects invalid or multicast Wake-on-LAN MAC
- **WHEN** the desktop receives a `lan.wol` command with `ff:ff:ff:ff:ff:ff` or `01:00:5e:00:00:01`
- **THEN** the handler refuses to transmit any packet and emits a `command_ack` with `ok: false`

### Requirement: `desktop_status` SHALL carry an optional additive `weekly_summary` object on Protocol v4
Within `companion-protocol` `v4`, the silent `desktop_status` payload SHALL accept an optional `"weekly_summary"` JSON object (`obj` tag) summarizing the Mac's rolling 7-day stability (`score`, `grade`, `uptime_pct`, `outage_count`, `total_downtime_s`, `wan_outages`, `router_outages`, `wifi_outages`, `peak_issue_window`, `sparkline`, `daily_scores`, `new_lan_count`, `unconfirmed_lan_count`, and `top_unconfirmed`). Older `v4` consumers SHALL ignore unknown optional keys; updated mobile consumers SHALL render the 7-day network health and unfamiliar dwell card on `Remote -> Overview` and `Remote -> Security`.

#### Scenario: `desktop_status` with `weekly_summary` validates against v4 event schema
- **WHEN** the desktop emits a `desktop_status` event including `weekly_summary`
- **THEN** `validate_event` and `event.schema.json` accept the event without bumping the protocol major version

### Requirement: Sealed `companion.hello` command SHALL convey paired mobile peer identity end-to-end encrypted
The `command` control vocabulary SHALL include `companion.hello`, sealed under the channel's XSalsa20-Poly1305 symmetric key on the ephemeral command route so the blind relay never observes plaintext device metadata. Upon opening a valid `companion.hello` command (or `_client` metadata attached to a control command), the desktop SHALL persist bounded peer identity fields (`peer_id`, `device_name`, `device_model`, `platform`, `os_version`, `app_version`, `first_seen`, `last_seen`) in a channel-scoped `0600` peer registry cleared on unpair or key rotation, and reply with a `command_ack` event.

#### Scenario: Mobile peer handshake updates desktop peer registry without leaking plaintext to relay
- **WHEN** a paired mobile app sends a sealed `companion.hello` command carrying `peer_id`, `device_model="iPhone 16 Pro"`, and `app_version="0.9.3+35"`
- **THEN** the desktop decrypts the command, records the peer in `diting-companion.peers.json` (`0600`), emits `command_ack(cmd="companion.hello", ok=true)`, and the relay sees only opaque ciphertext

### Requirement: Sealed `notifications.configure` command SHALL synchronize notification preferences end-to-end
The `command` control vocabulary SHALL include `notifications.configure`, allowing a paired mobile client to update the desktop's persistent `0600` notification preferences (`mode`, `desktop_banners`, `mobile_push`, `cooldown_s`, `categories`, `snooze_until`, `quiet_hours`) and receive a `command_ack` plus updated `notification_prefs` in `desktop_status`.

#### Scenario: Mobile updates notification mode to threats_only
- **WHEN** a paired mobile client sends a sealed `notifications.configure` command with `args={"mode": "threats_only"}`
- **THEN** the desktop persists `mode="threats_only"` to `notifications.json` (`0600`), applies it immediately to `PushPolicy` and `_watchdog`, and replies with `command_ack(cmd="notifications.configure", ok=true)`

### Requirement: Blind relay SHALL enforce zero-PII per-device APNs push preferences and channel-scoped collapse IDs
`POST /v1/channel/:id/apns` SHALL accept optional coarse delivery preferences (`enabled`, `critical_only`, `categories`, `cooldown_s`, `quiet_start_min`, `quiet_end_min`, `tz_offset_min`, `paused_until`) stored per `(channel, token)`, skip APNs delivery when suppressed while still storing the sealed envelope, and scope `apns-collapse-id` by channel prefix for all non-critical pushes.

#### Scenario: Disabled category on relay suppresses APNs push while storing envelope
- **WHEN** a mobile device registers APNs `prefs={"enabled": true, "categories": ["security"]}` and the desktop posts a non-critical `lan` envelope
- **THEN** the relay stores the envelope in D1 and broadcasts over WebSocket without sending an APNs alert push to that device
