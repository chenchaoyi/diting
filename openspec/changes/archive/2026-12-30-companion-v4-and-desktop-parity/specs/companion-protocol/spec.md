# companion-protocol Specification Delta

## MODIFIED Requirements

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

## ADDED Requirements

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
