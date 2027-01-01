# tui-shell Specification

## Purpose

Defines the diting TUI's top-level layout — the four-panel
arrangement (Connection / Diagnostics / Scan-or-BLE / Events), the
view-toggle mechanic that swaps Wi-Fi scan vs BLE list in place, the
modal-screen lifecycle, and the GroupedFooter convention. Capability
specs for the panel CONTENTS (wifi-scanning, bluetooth-scanning,
link-health, etc.) ride on top of this layout contract.

## Requirements

### Requirement: The TUI SHALL have exactly four stacked panels in a fixed order
The third-slot panel SHALL cycle through four views in this order: **Wi-Fi** → **BLE** → **Bonjour** → **LAN**, wrapping back to Wi-Fi. The `n` keystroke advances the cycle by one. The current view's panel SHALL be visible; the other three SHALL have `display=False` so the layout never reflows on toggle.

The fourth view's panel header is `LAN`. The cycle's stop labels (in both EN and ZH catalogs) are: `Wi-Fi`, `BLE`, `Bonjour`, `LAN`.

The LAN view's content rendering follows the existing lazy-poller pattern:

- **Before the first snapshot lands:** the panel renders a single dim-italic placeholder line `(sweeping subnet…)` (EN) / `(正在扫描子网…)` (ZH). The placeholder disappears as soon as the first `LANInventoryUpdate` snapshot lands.
- **After the first snapshot lands:** the panel renders one row per `LANHost` from the latest snapshot, sorted by IP ascending, with `is_self` and `is_gateway` hosts pinned to the top in that order with a `★` star marker.

#### Scenario: User cycles through all four views
- **WHEN** the user presses `n` four times starting from the Wi-Fi view
- **THEN** the third-slot panel cycles Wi-Fi → BLE → Bonjour → LAN → Wi-Fi; each panel renders its own contents; the Diagnostics panel's content tracks the active view

#### Scenario: User cycles into the LAN view before the first snapshot
- **WHEN** the user lands on the LAN view and the first sweep is still in flight
- **THEN** the LAN panel body shows a single dim-italic line `(sweeping subnet…)`; the line is replaced by the rows table as soon as the first snapshot arrives

### Requirement: Diagnostics panel content SHALL follow the active view
When the active view is `lan`, the Diagnostics panel SHALL render a LAN-side summary:

1. **Visible LAN inventory** — total host count, named-via-Bonjour count, unknown-vendor count.
2. **Subnet** — CIDR notation, with `· capped from /N` annotation when the netmask was wider than the effective cap (/24 by default, /22 with `DITING_LAN_INVENTORY_WIDE=1`).
3. **Last sweep** — relative time since the most recent ARP read.

Before the first snapshot lands the Diagnostics panel SHALL show a single dim-italic line `(sweeping subnet…)` instead of any of the above.

#### Scenario: User in LAN view, first snapshot has arrived
- **WHEN** the LAN poller has snapshot `hosts=17`, `named=4`, `unknown_vendor=2`, `subnet=192.168.1.0/24`, `last_sweep_at=8s ago`
- **THEN** Diagnostics renders `LAN inventory  17 hosts · 4 named (Bonjour) · 2 unknown vendor · subnet 192.168.1.0/24 · last sweep 8s ago`

#### Scenario: User in LAN view, no snapshot yet
- **WHEN** the LAN poller has been constructed but no `LANInventoryUpdate` has been emitted yet
- **THEN** Diagnostics renders one dim-italic line `(sweeping subnet…)`

### Requirement: Modal screens SHALL push onto a stack and Esc / their own letter SHALL close
Each modal SHALL be opened via `app.push_screen(...)` and SHALL close on Esc, `q`, or the same key that opened it. The bundled modals — HelpScreen (`?`), BasicsScreen (`b`), EventsScreen (`m`), BLEDetailScreen (`i`), LANDetailScreen (`i`), **LANProbeConsentScreen (`P`)** — all follow this convention. Modals SHALL render center-middle with a heavy-bordered box and a footer hint listing the close keys.

The `h` key SHALL NOT be bound to any action; the slot is reserved for a future per-view binding without colliding with the global help shortcut.

The `i` keystroke is **view-contextual**: on Wi-Fi it opens `WifiDetailScreen`, on BLE it opens `BLEDetailScreen`, on Bonjour it opens `BonjourDetailScreen`, on **LAN** it opens `LANDetailScreen`. Each detail modal closes via `Esc` / `i` / `q`.

`LANDetailScreen` SHALL render five sections:

1. **Identity** — Name, Class (when `device_class` is non-None), Vendor (normalized display), Vendor (IEEE) (dim continuation line with the raw IEEE registry string when `vendor_raw != vendor`), **Model** (when `upnp_model` is non-None, falling back to a parenthesised "(year)" / "(generation)" substring of `upnp_friendly_name` when that contains one), Role (when self or gateway).
2. **Network** — IP, MAC, Reverse DNS (when present), **Latency** (when `last_rtt_ms` is known), **TTL** (when `ttl` is known, format `<value> (<class>)` e.g. `64 (unix)`), **Reachable** (always rendered).
3. **Active discovery** — NBNS name, UPnP server header, UPnP friendly name, UPnP model. Section header is always rendered when active probing has run for this host; lines are omitted individually when their respective field is None. When no active-discovery field is populated, render a single dim-italic placeholder line `(not probed)` (EN) / `（未主动探测）` (ZH).
4. **Bonjour services** — list of category names when `bonjour_services` is non-empty; otherwise a single dim-italic placeholder line `(no Bonjour services)` (EN) / `（无 Bonjour 服务）` (ZH).
5. **Activity** — First seen, Last seen. When `(now - first_seen) < 24 h`, the First-seen value SHALL be styled bold to surface freshness.

The **Latency** row SHALL render `XX.X ms` from `last_rtt_ms`. When `last_rtt_ms` is None the row SHALL be omitted.

The **Reachable** row SHALL render:
- `this sweep` (EN) / `此次扫描` (ZH) when `last_reachable_at` is within the last sweep cadence
- A relative duration via `_format_duration_short` when older
- `never` (EN) / `从未` (ZH) when `last_reachable_at` is None

#### Scenario: User opens LAN detail on a row
- **WHEN** the user is on the LAN view, presses `down` to land on a row, then presses `i`
- **THEN** `LANDetailScreen` pushes onto the stack; the underlying view stays mounted; pressing `i` or `Esc` closes the modal back to the LAN view with the cursor row preserved

#### Scenario: User opens LAN detail on a host with known latency and TTL
- **WHEN** the user opens LANDetailScreen on a row whose `last_rtt_ms=2.4`, `ttl=64`, `ttl_class="unix"`, and `last_reachable_at` is within the last sweep cadence
- **THEN** the Network section renders `Latency 2.4 ms`, `TTL 64 (unix)`, `Reachable this sweep`

#### Scenario: User opens LAN detail on a host with NBNS + UPnP enrichment
- **WHEN** the user opens LANDetailScreen on a host whose `nbns_name="LAB-PRINTER-01"`, `upnp_server="Linux/3.10 UPnP/1.0 HiSense"`, `upnp_friendly_name="Living Room TV"`, `device_class="tv"`
- **THEN** the Identity section's Class row renders `Class: tv`; the Model row renders `Model: Living Room TV` (from `upnp_friendly_name` when `upnp_model` is None); the Active discovery section renders `NBNS LAB-PRINTER-01`, `UPnP server Linux/3.10 UPnP/1.0 HiSense`, `Friendly name Living Room TV`

#### Scenario: User opens LAN detail when no probe has run for that host
- **WHEN** the user opens LANDetailScreen on a row whose four active-discovery fields are all None
- **THEN** the Active discovery section header is rendered, followed by a single dim-italic line `(not probed)` (EN) / `（未主动探测）` (ZH)

#### Scenario: First-seen bold when fresh
- **WHEN** the user opens LANDetailScreen on a row whose `first_seen` is 4 hours ago
- **THEN** the Activity section's First seen value is rendered in bold (signalling freshness); when the row is 48 hours old the value is rendered in the normal style

#### Scenario: User opens LAN detail on a never-reached host
- **WHEN** the user opens LANDetailScreen on a row whose `last_rtt_ms=None` and `last_reachable_at=None` (kernel ARP entry pre-existing from before diting started, host has since gone offline)
- **THEN** the Network section's Latency row is omitted; the Reachable row renders `never`

#### Scenario: User opens LAN detail on a host with no Bonjour services
- **WHEN** the user opens LANDetailScreen on a row whose `bonjour_services` is empty
- **THEN** the Bonjour services section header is still rendered, followed by a single dim-italic line `(no Bonjour services)`; the section is NOT omitted entirely

#### Scenario: User opens help, reads, closes
- **WHEN** the user presses `?` then `Esc`
- **THEN** HelpScreen pushes onto the stack, the underlying view stays mounted underneath, Esc pops it back to the main view

#### Scenario: User opens BLE detail, presses `i` to close
- **WHEN** the user presses `i` on a BLE row, then `i` again
- **THEN** BLEDetailScreen pushes, then pops; the cursor row is unchanged

#### Scenario: Pressing `h` is a no-op
- **WHEN** the user presses `h` from any view
- **THEN** nothing happens; the key is intentionally unbound so it is free for a future shortcut without colliding with the global help binding

### Requirement: The LAN row SHALL include a one-cell Class column and prepend `[new]` chip for hosts new today
The LAN panel's row layout SHALL gain a new fixed-width Class column inserted as the **leftmost data column** (immediately after the optional `[new]` chip and immediately before the existing Vendor column). The column SHALL be `_COL_LAN_CLASS = 8` cells wide and render `LANHost.device_class` (or the empty string when None).

The final row layout (left → right) SHALL be:

```
[new]  class    vendor              name                    IP               MAC                last seen
```

Rationale: putting class first follows the Fing UX reference (design D14) — Type is the column users scan first; the same vendor (e.g. H3C) can be a router / AP / switch / IoT bridge, and the class disambiguates faster than vendor.

Rows whose `(now - first_seen) < 24 h` SHALL be prefixed with a `[new]` (EN) / `[新]` (ZH) chip in the existing dim-cyan style used by other subtitle chips. The chip prepends to the row line before the Class column. Rows older than 24 h SHALL NOT carry the chip.

The column-header line SHALL be extended to place the new Class column header (`class`) before the Vendor column header (`vendor`).

#### Scenario: Row for a TV first seen 2 hours ago
- **WHEN** the LAN poller emits a snapshot where one host has `first_seen` 2 h ago, `device_class="tv"`, `vendor="Hisense"`, `nbns_name="LIVING-ROOM-TV"`
- **THEN** the row line begins with `[new]` (in dim cyan), followed by `tv` (class), then `Hisense` (vendor), then `LIVING-ROOM-TV` (name), then IP, MAC, age

#### Scenario: Row for an IP camera
- **WHEN** the LAN poller emits a snapshot where one host has `device_class="camera"`, `vendor="Hikvision"`, `nbns_name=None`, `upnp_friendly_name="DS-2CD2143G2-IU"`
- **THEN** the row's Class column renders `camera`; the Vendor column renders `Hikvision`; the Name column renders `DS-2CD2143G2-IU`

#### Scenario: Row for a smart-home gateway
- **WHEN** the LAN poller emits a snapshot where one host has `device_class="smart-home"`, `vendor="Tuya"`
- **THEN** the row's Class column renders `smart-home`

#### Scenario: Row for an old host with no class
- **WHEN** the LAN poller emits a snapshot where one host has `first_seen` 48 h ago and `device_class=None`
- **THEN** the row does NOT carry the `[new]` chip; the Class column renders as empty padding (column width preserved)

### Requirement: The LAN view SHALL bind uppercase `P` to a public-scene one-shot active probe consent modal
When the active scene is `public` AND `DITING_LAN_PROBE` is unset (i.e. active probing is currently off in this scene), the LAN view SHALL bind uppercase `P` to `app.push_screen(LANProbeConsentScreen(...))`. The key SHALL be a no-op when probing is already enabled (home/office/audit scenes, or `DITING_LAN_PROBE=1`).

`LANProbeConsentScreen` SHALL render center-middle with a heavy-bordered box and SHALL display:

1. The current scene (`Scene: public`) and the connected SSID (`Network: <ssid>` or `Network: (disassociated)`).
2. An enumeration of the exact UDP packets that will be sent: `NBNS UDP 137 unicast`, `SSDP M-SEARCH UDP 1900 multicast`, `mDNS UDP 5353 multicast`.
3. A consequences statement listing: "other guests' devices receive your probes", "hotel / airport IDS may flag this as scanning", "captive portals may rate-limit or disconnect".
4. A "One-shot probe. Re-confirm next time." line.
5. A footer with `[ esc cancel ]   [ y probe now ]`.

The `y` confirm key SHALL be **inactive** for the first 2 seconds the modal is open. During the cooldown the footer SHALL render `[ esc cancel ]   [ wait 2s ]` (with the second button in dim style). After the cooldown the second button SHALL render `[ y probe now ]` in normal style. Pressing `y` during the cooldown SHALL be silently ignored.

On `y` after cooldown, the modal SHALL:

1. Append a `LANActiveProbeConsentedEvent` to the JSONL log via `EventLogger.emit_lan_active_probe_consented(...)`.
2. Set the poller's `_one_shot_probe_armed` flag to True.
3. Call `poller.force_now()` to schedule an immediate sweep.
4. Close the modal.

On `esc` the modal SHALL close without side effect.

While `_one_shot_probe_armed` is True, the LAN view's subtitle SHALL include a `[probing]` (EN) / `[探测中]` (ZH) chip in the same style as other subtitle chips. The chip SHALL be removed after the probe sweep completes and the resulting `LANInventoryUpdate` lands.

#### Scenario: User confirms after cooldown
- **WHEN** active scene is `public`, the LAN view is focused, the user presses `P`, waits 2 s, presses `y`
- **THEN** the modal closes; a `lan_active_probe_consented` JSONL line is emitted; the LAN subtitle gains a `[probing]` chip; the next sweep runs NBNS + SSDP + mDNS-meta once; after that sweep's snapshot lands, the chip is removed

#### Scenario: User press-throughs are ignored during cooldown
- **WHEN** the user presses `P` and then `y` within 500 ms
- **THEN** no event is logged, no probe runs, the modal stays open in the cooldown state

#### Scenario: User cancels with esc
- **WHEN** the user presses `P` then `esc` at any point (before or after cooldown)
- **THEN** the modal closes; no event is logged; no probe runs; `_one_shot_probe_armed` stays False

#### Scenario: P binding inactive in home scene
- **WHEN** active scene is `home` and the user presses `P` in the LAN view
- **THEN** nothing happens (no modal, no event); scene-default probing already runs every sweep

#### Scenario: P binding inactive when env override on
- **WHEN** active scene is `public` BUT `DITING_LAN_PROBE=1` is set in the environment
- **THEN** `P` does nothing because probing is already running every sweep

**Filter cycle extension** — EventsScreen SHALL accept eight filter buckets instead of five:

| Key | Bucket | Event types |
|---|---|---|
| `0` | `all` | every event in the ring |
| `1` | `roam` | `roam` |
| `2` | `rf_stir` | `rf_stir` |
| `3` | `latency` | `latency_spike` AND `loss_burst` (existing folded bucket) |
| `4` | `link_state` | `link_state` |
| `5` | `ble` | `ble_device_seen` AND `ble_device_left` (NEW) |
| `6` | `bonjour` | `bonjour_service_seen` AND `bonjour_service_left` (NEW) |
| `7` | `lan` | `lan_host_seen`, `lan_host_left`, `lan_host_dhcp_rotation` (NEW) |

The HelpScreen documentation for EventsScreen SHALL list all eight buckets.

#### Scenario: User filters Events modal to BLE only
- **WHEN** the user opens EventsScreen via `m` and presses `5`
- **THEN** the rendered list shows only `ble_device_seen` and `ble_device_left` entries from the ring; the filter indicator updates to `ble`

#### Scenario: User cycles past the legacy filter buckets
- **WHEN** the user presses `7` from any earlier filter bucket
- **THEN** the filter advances to `lan` and the list re-renders to only LAN-side transition events

### Requirement: EventsPanel SHALL format the twelve event types with type-prefix tags
`EventsPanel.append_event` SHALL render each event with a leading bracket-tag identifying its type, followed by a short type-specific summary. The full tag set is:

| Tag | Event type(s) |
|---|---|
| `[ROAM]` | `roam` |
| `[STIR]` | `rf_stir` |
| `[LATENCY]` | `latency_spike` |
| `[LOSS]` | `loss_burst` |
| `[LINK]` | `link_state` |
| `[BLE]` | `ble_device_seen` / `ble_device_left` (NEW) |
| `[BJ]` | `bonjour_service_seen` / `bonjour_service_left` (NEW) |
| `[LAN]` | `lan_host_seen` / `lan_host_left` / `lan_host_dhcp_rotation` (NEW) |

The seven new event types' rendered formats:

- `[BLE] device seen: <vendor> · <label>`
- `[BLE] device left: <vendor> · <label> · <duration>`
- `[BJ] service seen: <category> · <host>` (or `(unknown)` when category blank)
- `[BJ] service left: <category> · <host> · <duration>`
- `[LAN] host seen: <vendor> · <name-or-ip>` (`name` = bonjour_name OR hostname OR IP)
- `[LAN] host left: <vendor> · <name-or-ip> · <duration>`
- `[LAN] <vendor> · <name-or-ip> moved <previous_ip> → <new_ip>`

The `<label>` (name slot) for the two `[BLE]` formats SHALL follow the **same name cascade as the BLE list row** (`_ble_row_line`), via a single shared resolver so the two paths cannot drift: helper `name` → `(rotating ID)` when the name is a high-entropy rotating identifier → `device_type` (e.g. *Find My target*) → `device_class` (e.g. *iPhone*) → `(unknown)` as the terminal fallback (the name slot NEVER renders `(anonymous)`).

The `<vendor>` slot SHALL mirror the BLE list's vendor cell: the resolved vendor when present; otherwise `(anonymous)` ONLY when the event carries no vendor, no name, no `device_type`, no `device_class`, and no service categories (the `is_silent_device` definition, approximated from the event's own fields); otherwise `(unknown)`. This places `(anonymous)` in the same conceptual slot as the BLE list (the vendor cell) and makes `(anonymous)` mean exactly one thing — zero identifying information — across the diagnostic strip, the BLE list, and the events surface.

The verb "seen" — not "joined" — matches the canonical event type names (`ble_device_seen`, `bonjour_service_seen`, `lan_host_seen`) and the ZH translation (`出现` ≈ "appeared / seen"). These events fire on passive first observation (strangers' phones walking past, mDNS announces on the link, ARP cache entries appearing), NOT on a deliberate user-initiated association.

Each rendered line SHALL be at most one terminal row even on narrow widths; rendering SHALL use `fit_cells` for the long-name segment.

#### Scenario: BLE seen line with helper name
- **WHEN** a `BLEDeviceSeenEvent` with `name="Magic Keyboard"`, `vendor="Apple, Inc."` flows through `append_event`
- **THEN** the EventsPanel surfaces a line `[BLE] device seen: Apple, Inc. · Magic Keyboard`

#### Scenario: BLE seen line falls back to decoded class, not (anonymous)
- **WHEN** a `BLEDeviceSeenEvent` with `name=None`, `vendor="Apple, Inc."`, `device_type=None`, `device_class="iPhone"` flows through `append_event`
- **THEN** the line is `[BLE] device seen: Apple, Inc. · iPhone` — NOT `· (anonymous)`

#### Scenario: BLE seen line uses (unknown) when vendor known but nothing else
- **WHEN** a `BLEDeviceSeenEvent` with `name=None`, `vendor="HUAWEI Technologies"`, `device_type=None`, `device_class=None`, `service_categories=()` flows through `append_event`
- **THEN** the line is `[BLE] device seen: HUAWEI Technologies · (unknown)` — `(anonymous)` is reserved for the zero-information case

#### Scenario: BLE seen line is (anonymous) only when truly silent
- **WHEN** a `BLEDeviceSeenEvent` with `name=None`, `vendor=None`, `device_type=None`, `device_class=None`, `service_categories=()` flows through `append_event`
- **THEN** the line is `[BLE] device seen: (anonymous) · (unknown)` — `(anonymous)` occupies the vendor slot (mirroring the BLE list vendor cell + the diagnostic strip's `is_silent_device` count), the name slot falls back to `(unknown)`

#### Scenario: LAN DHCP rotation line
- **WHEN** a `LANHostDHCPRotationEvent` with `mac="de:ad:be:ef:00:01"`, `vendor="Apple, Inc."`, `bonjour_name="ccy-MBP24-M4-Office"`, `previous_ip="192.168.1.42"`, `new_ip="192.168.1.77"` flows through `append_event`
- **THEN** the line is `[LAN] Apple, Inc. · ccy-MBP24-M4-Office moved 192.168.1.42 → 192.168.1.77`

### Requirement: EventsScreen SHALL fold at-launch BLE seens into one expandable summary row
The `EventsScreen` modal (`m`) SHALL collapse each contiguous run of `BLEDeviceSeenEvent`s carrying `at_launch=True` into a single **summary row** in place of the individual rows, so the startup census does not bury genuine mid-session transitions. The fold SHALL be render-only: the underlying `EventRing` and the JSONL log SHALL retain every individual event. Nothing SHALL be hidden — the summary row SHALL be expandable to reveal every folded event.

The summary row SHALL render the count and a vendor breakdown: `session start · {N} devices already present` followed by the top vendors by descending count (e.g. `(Apple, Inc. ×8 · Microsoft ×5 · …)`), capping the inline breakdown at the top three vendors with a trailing `· …` when more exist. Folded seens with no resolvable vendor SHALL count under `(unknown)` / `(anonymous)` per the same placeholder rule as the per-row format.

Pressing Enter or `→` in `EventsScreen` SHALL toggle the at-launch census between collapsed (the summary row only) and expanded (the summary row followed by the individual cascade-formatted rows rendered in place beneath it). The default state SHALL be collapsed. The summary row SHALL carry an inline hint communicating the affordance (`enter to expand` when collapsed, `enter to collapse` when expanded). When no at-launch census fold exists, Enter/`→` SHALL be a no-op.

Post-launch BLE seens (`at_launch=False`), all `BLEDeviceLeftEvent`s, and all non-BLE events SHALL render individually as before — only the at-launch census run is folded. The fold SHALL be orthogonal to the `[5] BLE` filter bucket (the bucket filters by event type; the fold still applies within it). When the active filter excludes BLE seens, no summary row SHALL appear.

#### Scenario: At-launch census folds to one row
- **WHEN** the session start produced 20 `BLEDeviceSeenEvent`s with `at_launch=True` (8 Apple, 5 Microsoft, 7 others) and the user opens `EventsScreen`
- **THEN** the modal shows a single collapsed summary row `session start · 20 devices already present (Apple, Inc. ×8 · Microsoft ×5 · …)` in place of the 20 individual rows; the genuine post-launch events render below it individually

#### Scenario: Expanding the summary reveals every folded device
- **WHEN** the user presses Enter (or `→`) in `EventsScreen`
- **THEN** the summary row's hint flips to `enter to collapse` and the 20 individual cascade-formatted BLE-seen rows render beneath it; pressing Enter again re-collapses to the summary alone

#### Scenario: Mid-session arrival is never folded
- **WHEN** a device first appears and graduates at session minute 5 (so its `BLEDeviceSeenEvent.at_launch == False`)
- **THEN** its row renders individually in `EventsScreen`, outside any census summary row

#### Scenario: JSONL log is unaffected by the fold
- **WHEN** 20 at-launch seens fold into one summary row in the modal AND a `--log` sink is active
- **THEN** the JSONL file contains all 20 `ble_device_seen` lines (each with `at_launch:true`); the fold changed only the modal rendering

### Requirement: The footer SHALL be a single GroupedFooter with three semantic groups
`GroupedFooter` SHALL split the App's bindings into three groups
separated by `│` dividers, in this order:

1. **App** — `quit`, `pause`
2. **Scan / view** — `rescan`, `cycle sort`, `toggle view`, `zoom`,
   and — on the Wi-Fi view only — `re-roam`
3. **Modals** — `events`, `companion`, `help`, `basics`

This grouping is more readable than Textual's flat default Footer
on a tool with this many bindings, and gives the user a faster path to
"is this an app control or a scan action?". The `companion` binding
(`k`, the pairing screen) lives in the Modals group alongside the other
screen-pushers. The `re-roam` binding (`c`) is a Wi-Fi-link action:
it SHALL be shown and active only while the Wi-Fi view is active —
on the BLE / Bonjour / LAN views the key SHALL do nothing and the
footer SHALL omit it.

#### Scenario: User reads the footer on the Wi-Fi view
- **WHEN** they look at the bottom of the TUI while the Wi-Fi view is active
- **THEN** they see `quit  pause  │  rescan  sort  view  zoom  reroam  │  events  companion  help  basics` (or the ZH equivalent)

#### Scenario: Re-roam absent off the Wi-Fi view
- **WHEN** the BLE, Bonjour, or LAN view is active
- **THEN** the footer has no `reroam` entry and pressing `c` does not bounce the Wi-Fi link

### Requirement: The active list panel SHALL maximize in place via `z`
The App SHALL bind `z` to an in-place zoom of the active list-view
panel (Wi-Fi scan / BLE / Bonjour / LAN): the live panel widget fills
the screen while polling updates, sort cycling, row selection and
inspect continue to work on it unchanged. Pressing `z` again or `Esc`
SHALL restore the normal stacked layout. Cycling views with `n` while
zoomed SHALL keep the zoom on the newly active panel (minimize before
the visibility flip, re-maximize after). Zoom SHALL only act on the
default screen — it SHALL NOT fire while a modal screen is open, and
the `Esc` restore SHALL NOT shadow any modal's own `Esc` binding.

#### Scenario: User zooms a dense BLE list
- **WHEN** the BLE view is active and the user presses `z`
- **THEN** the BLE panel fills the screen, keeps receiving live updates, and `up`/`down`/`enter` still select and inspect rows

#### Scenario: Zoom restores
- **WHEN** a panel is maximized and the user presses `z` (or `Esc`)
- **THEN** the normal stacked layout returns

#### Scenario: Zoom follows the view cycle
- **WHEN** a panel is maximized and the user presses `n`
- **THEN** the newly active view's panel is the maximized one

#### Scenario: Zoom is inert under modals
- **WHEN** a modal screen (events, help, detail) is open
- **THEN** `z` does not maximize anything and `Esc` closes the modal as before

### Requirement: List-panel waiting states SHALL render the animated listening mark
Each list-view panel SHALL render, in its waiting state (no rows yet
— Wi-Fi scan / BLE / Bonjour / LAN), the pixel-art diting mark
(the brand header's half-block rendering, geometry unchanged) above
the existing localized dim-italic waiting caption, with a single radar
pulse dot travelling away from the antenna. The animation SHALL tick
at most 2 Hz and ONLY while the panel is visible AND in its waiting
state AND polling is not paused: data arriving replaces the mark with
rows immediately, hiding the panel or pausing polling freezes/stops
the animation, and frame 0 (no dot) SHALL be the deterministic first
paint so snapshot captures are stable. Populated panels SHALL carry
zero animation-timer cost (timer paused, not merely no-opped).

#### Scenario: LAN sweep shows the listening mark
- **WHEN** the LAN view is active and the first sweep has not returned
- **THEN** the panel shows the beast mark with the travelling pulse above `(sweeping subnet…)`

#### Scenario: Rows clear the mark
- **WHEN** the first inventory update with hosts lands
- **THEN** the mark and pulse disappear and the host rows render as before

#### Scenario: Pause freezes the pulse
- **WHEN** the user presses `p` while a waiting panel is visible
- **THEN** the pulse stops advancing (the sweep is not running, so the listening picture must not pretend it is)

#### Scenario: Hidden panels do not animate
- **WHEN** the user cycles to another view while a panel is still waiting
- **THEN** the hidden panel's animation timer is paused and costs nothing

### Requirement: Hidden bindings SHALL exist for power-user navigation
The footer SHALL only show the ten primary bindings. Additional
bindings — BLE row navigation (`up`, `down`, `enter`, `i`), modal
filter-cycling (`0`/`1`/`2`/`3`/`4` in the events modal),
scroll-within-modal — SHALL exist with `show=False` and SHALL be
documented in the help modal but NOT clutter the footer.

#### Scenario: User opens help to find arrow-key behavior
- **WHEN** they press `h`
- **THEN** the help modal lists every binding including the hidden ones

### Requirement: The header SHALL show title + clock; the subtitle SHALL describe the live state
The TUI SHALL render a custom `BrandHeader` widget at the top of
the screen — a four-row Horizontal container with the diting radar
mark on the left and a three-line title / subtitle / clock stack on
the right, separated from the panels below by a one-cell-tall
`tall` border in brand orange (`#fea62b`).

The radar mark SHALL be rendered with Unicode half-block characters
(`▀` / `█` / `▄`) in foreground `#fea62b`, matching the pixel grid
of `docs/design/diting-design/assets/logo-mark.svg`. The mark MUST
NOT be replaced by an icon font or PNG.

The right-hand stack SHALL render exactly three lines, top to
bottom:

1. The current local time as `HH:MM:SS`, right-aligned, dim-styled.
2. The App's `title` attribute (already pinned to `diting v<version>`
   by the version Requirement), bold-styled.
3. The App's `sub_title` attribute (the short live-updated string
   built by `_build_subtitle()` — `view: ... · scan Ns · PAUSED`
   when paused), dim-styled.

The header SHALL react to changes in `App.title` and `App.sub_title`
without explicit notification from the call site (i.e. the widget
watches those reactives and re-renders), so existing `self.sub_title
= ...` assignments continue to drive the live state.

#### Scenario: Title bar shows the brand mark + version + subtitle
- **WHEN** the user launches the TUI
- **THEN** the rendered top of the screen contains at least one Unicode half-block glyph (`▀`, `█`, or `▄`) on the left in brand orange
- **AND** the App's `title` text (`diting v<X.Y.Z>`) is visible to its right
- **AND** the App's `sub_title` text (`view: wifi · scan 7s` by default) is visible below the title
- **AND** a clock reading `HH:MM:SS` is right-aligned on the top row of the header

#### Scenario: User pauses polling
- **WHEN** the user presses `p`
- **THEN** the subtitle line of the header updates from `view: wifi · scan 7s` to `view: wifi · scan 7s · PAUSED` immediately, without the user pressing any other key
- **AND** the brand mark and title remain unchanged

#### Scenario: User toggles to BLE view
- **WHEN** the user presses `n` from the Wi-Fi view
- **THEN** the subtitle line updates from `view: wifi · ...` to `view: ble · ...`
- **AND** the brand mark and title remain unchanged

### Requirement: TUI visual language SHALL conform to the design system
The diting TUI and any UI-adjacent surface (README, marketing snapshots, modals, slide decks, docs site) SHALL conform to the design system at `docs/design/diting-design/`. That directory (`README.md`, `colors_and_type.css`, `SKILL.md`, `assets/`) is the single source of truth for visual language and copy voice. Reviewers MAY block any PR that introduces:

- a hex value not declared as a CSS custom property in
  `docs/design/diting-design/colors_and_type.css`
- a font face other than Fira Code or JetBrains Mono on a mono
  surface (TUI, snapshot title bars, code blocks)
- emoji in user-visible strings (Unicode glyphs like `σ`, `↔`,
  `⚠`, `▁▂▃▄▅▆▇█`, `→` ARE NOT emoji and ARE allowed)
- imports of icon libraries (Lucide, Heroicons, Material
  Symbols, etc.); the only mark is `docs/design/diting-design/assets/logo-mark.svg`
  (or the wordmark `logo.svg`)
- copy that capitalises the brand (`Diting`, `DITING`, `Wifiscope`)
  outside of shell env vars (`DITING_*`) where uppercase is
  required by the platform
- copy that uses first-person plural (`we`, `our`) where the
  brand voice is second-person (`you`)
- empty-state strings that are not parenthesised italic
  (`(scanning…)`, `(no APs from last scan — likely throttle, retrying)`)
- panel chrome that uses rounded "card" containers, gradients,
  drop shadows other than `--shadow-window` / `--shadow-modal`,
  or borders other than the heavy 1px orange box-drawing frame

The Requirement points at `docs/design/diting-design/` rather than
embedding hex values inline so future palette adjustments don't
require a spec amendment — the canonical file is the contract.

#### Scenario: A new PR adds an off-palette hex value to the TUI theme
- **WHEN** a PR introduces `color: "#3a92e8"` in `src/diting/tui.py`
- **AND** `#3a92e8` is not present anywhere in `docs/design/diting-design/colors_and_type.css`
- **THEN** the reviewer SHALL block the PR with a citation to this Requirement
- **AND** the contributor SHALL substitute a CSS custom property already declared in the design system or surface a real new-token request before merging

#### Scenario: A new PR adds an emoji to a help modal string
- **WHEN** a PR adds `t("📡 Scanning Wi-Fi…")` to `src/diting/i18n.py`
- **THEN** the reviewer SHALL block the PR with a citation to this Requirement
- **AND** the contributor SHALL replace the emoji with prose, a Unicode functional glyph (e.g. `σ`, `↔`), or remove the decoration entirely

#### Scenario: A new PR introduces a Lucide icon import to a Textual widget
- **WHEN** a PR adds `from textual_lucide import Icon` (or any equivalent icon library) anywhere under `src/diting/`
- **THEN** the reviewer SHALL block the PR with a citation to this Requirement
- **AND** the contributor SHALL either drop the icon or, if the surface genuinely needs a mark, use `docs/design/diting-design/assets/logo-mark.svg` for brand placement only

### Requirement: Each list-style view panel SHALL share the same row-select + inspect gesture contract
All four list-style view panels — Wi-Fi, BLE, Bonjour, **LAN** — SHALL implement the same row-cursor + inspect contract:

- `up` / `down` move the cursor among the panel's rows; the cursor highlights via row-level `reverse` styling.
- `enter` or `i` opens the detail modal for the selected row.
- A mouse click on a row selects + opens the modal in one gesture.
- The modal closes on `Esc` / `i` / `q`; the cursor row is preserved.

The LAN panel's row key for cursor tracking SHALL be the host's MAC (`mac.lower()`). When a tracked MAC drops out of the latest snapshot, the cursor SHALL clear gracefully — the next render's row is not assumed to exist.

#### Scenario: LAN cursor stable across re-sort
- **WHEN** the user selects a LAN row, then the next snapshot reshuffles row order (e.g. a host's `last_seen` updates and changes ordering)
- **THEN** the cursor stays on the same MAC's row, wherever it now sits

#### Scenario: LAN cursor target drops out of snapshot
- **WHEN** the selected MAC is not present in the next snapshot (host went silent and aged out)
- **THEN** the cursor clears; no exception is raised; the panel renders the new snapshot with no selection

### Requirement: The App title SHALL include the running version
`DitingApp.title` SHALL be set to `"diting v<version>"` where `<version>` is the value of `importlib.metadata.version("diting")`. The Textual header renders this on the left of the screen, so the user always sees the running version without pressing any key.

If `importlib.metadata.version("diting")` raises `PackageNotFoundError`, the title SHALL fall back to `"diting v0+unknown"` — the TUI MUST NOT fail to start.

#### Scenario: Title bar shows the running version
- **WHEN** the user launches the TUI
- **THEN** the App's `title` attribute equals `diting v<X.Y.Z>` where `<X.Y.Z>` matches the installed package version
- **AND** the version remains visible throughout the session — toggling views does not erase it

#### Scenario: Subtitle is unaffected
- **WHEN** the user toggles views or pauses polling
- **THEN** `sub_title` continues to render the existing session-state bits (`view: ... · scan Ns · PAUSED`)
- **AND** `title` remains `diting v<version>`

### Requirement: Wi-Fi-anchored event lines SHALL surface the affected SSID alongside the BSSID / AP-name
The Events panel's renderer for `RoamEvent` and `RFStirEvent` SHALL include the associated SSID (carried by the event itself) as part of the event line:

- `RoamEvent`: when `previous_ssid == new_ssid` (the common case — band switch within an ESS, or inter-AP roam keeping the same network) the line SHALL render a single `SSID: <name>` segment after the BSSID arrow. When the SSIDs differ the line SHALL render `SSID: <prev> → <new>` using the same arrow glyph as the BSSID pair. When both SSIDs are `None` OR both are `""` (hidden) the SSID segment SHALL be omitted entirely; `SSID: n/a` SHALL NOT appear.
- `RFStirEvent`: when `ssid` is a non-empty string the line SHALL append `· SSID <name>` after the location body. When `ssid` is `None` or `""` the segment SHALL be omitted.

AP-name rendering is unchanged: it continues to come from `format_bssid` (roam line) and `event.location` (rf_stir line), both of which read `aps.yaml` via `NetworkInventory`. SSID context is additive — a fully-populated `aps.yaml` keeps showing the friendly AP name, and an empty inventory keeps showing the cluster label / raw BSSID; both cases gain the SSID segment for free.

i18n: the new wrapper strings (`SSID: {ssid}`, `SSID: {prev} → {new}`, `SSID {ssid}`) SHALL be added to the EN + ZH catalogs.

#### Scenario: Roam between band siblings on the same SSID
- **WHEN** the event ring contains a `RoamEvent` with `previous_ssid="tedo"` and `new_ssid="tedo"`
- **THEN** the rendered line carries `SSID: tedo` exactly once, after the BSSID arrow segment

#### Scenario: Roam across two distinct SSIDs
- **WHEN** the event has `previous_ssid="home"` and `new_ssid="office"`
- **THEN** the rendered line carries `SSID: home → office`

#### Scenario: Roam with both SSIDs unknown (TCC redacted)
- **WHEN** the event has `previous_ssid=None` and `new_ssid=None`
- **THEN** the rendered line OMITS the SSID segment; the BSSID arrow segment renders unchanged

#### Scenario: Hidden SSID on both sides
- **WHEN** the event has `previous_ssid=""` and `new_ssid=""` (CoreWLAN returns empty string for hidden SSIDs)
- **THEN** the rendered line OMITS the SSID segment; empty strings are not surfaced as `SSID: `

#### Scenario: RF stir with a known SSID
- **WHEN** the event has `ssid="tedo_5G"` and `location="?af:5e:9d"`
- **THEN** the rendered line reads `?af:5e:9d 处 RF 扰动 σ 4.8 dB · 中 · SSID tedo_5G` (positions of i18n decorations may vary; the `SSID tedo_5G` segment is present)

#### Scenario: RF stir without an SSID
- **WHEN** the event has `ssid=None`
- **THEN** the rendered line is unchanged from the legacy (pre-enrichment) shape — the trailing `· SSID …` segment is absent

### Requirement: The subtitle SHALL include a scene chip
The `BrandHeader`'s subtitle line (rendered from `App.sub_title` / `_build_subtitle()`) SHALL include the active scene as a short chip alongside the existing view name and scan-interval indicator. The chip uses dim styling consistent with the rest of the subtitle.

Format (EN):

```
view: Wi-Fi · scan 7s · [home]
```

Format (ZH):

```
视图：Wi-Fi · 扫描间隔 7s · [家]
```

The chip text is the scene name in the active locale (EN catalog: `home` / `office` / `public` / `audit`; ZH catalog: `家` / `公司` / `公共` / `排查`). The square brackets are part of the format and are NOT locale-dependent.

The subtitle SHALL re-render when the active view or scan interval changes; the scene chip itself never changes during a session (scene is fixed at startup), but it MUST be re-rendered with the subtitle to remain visible after each refresh.

#### Scenario: EN home scene chip
- **WHEN** `diting --scene home` is launched in an EN locale
- **THEN** the subtitle reads `view: Wi-Fi · scan 7s · [home]`

#### Scenario: ZH office scene chip
- **WHEN** `diting --scene office --lang zh` is launched
- **THEN** the subtitle reads `视图：Wi-Fi · 扫描间隔 7s · [公司]`

#### Scenario: Audit scene visible in title
- **WHEN** `diting --scene audit` is launched
- **THEN** the subtitle includes `[audit]` (EN) or `[排查]` (ZH) — a fast visual indicator that all gating is disabled

### Requirement: Scene classification SHALL print a one-line banner at startup
When the scene was resolved by `scenes.yaml` lookup or by the auto-detect heuristic (i.e. `scene_source ∈ {yaml, auto}`), diting SHALL print exactly one line to **stderr** before launching the TUI / monitor, explaining the choice. The banner format is:

EN:
- `auto-detected scene: <scene> (<reason>)` — for source `auto`
- `pinned scene: <scene> (matched "<key>" in scenes.yaml)` — for source `yaml`
- `scene: home (default — no Wi-Fi connection at startup)` — for source `default` when no connection is available

ZH equivalents in the matching catalog. The banner SHALL go to **stderr** (not stdout) so that `diting monitor > out.jsonl` streams stay clean. When `DITING_SCENE_QUIET=1` is set, the banner SHALL be suppressed (for users / scripts that want silent startup).

When the scene was resolved by `--scene` flag or `DITING_SCENE` env var (source `cli` or `env`), NO banner is printed — the user already knows what they asked for.

The banner SHALL fire exactly once per session, before the TUI's alt-screen takes over (so it stays visible in the shell's scroll-back after diting exits).

#### Scenario: auto-detect banner names the reason
- **WHEN** diting launches on a WPA2 Enterprise network without `--scene` / env / yaml
- **THEN** stderr carries one line: `auto-detected scene: office (WPA2 Enterprise auth)`

#### Scenario: scenes.yaml hit banner names the match key
- **WHEN** `scenes.yaml` contains `{ ssid: Meituan, scene: office }` and diting launches connected to `Meituan`
- **THEN** stderr carries one line: `pinned scene: office (matched "Meituan" in scenes.yaml)`

#### Scenario: explicit `--scene` is silent
- **WHEN** diting launches with `--scene office`
- **THEN** no scene banner is printed

#### Scenario: DITING_SCENE_QUIET=1 suppresses the banner
- **WHEN** `DITING_SCENE_QUIET=1 diting` is invoked on a WPA2 Enterprise network
- **THEN** the scene is still resolved to `office` (auto), the chip still shows in the TUI, but no banner is printed

### Requirement: EventsScreen SHALL collapse consecutive duplicate BLE-seen rows under a `×N` group
The EventsScreen modal renderer SHALL group runs of consecutive `BLEDeviceSeenEvent` entries whose `(vendor, name_label)` tuple is identical into a single rendered row with a `×N` suffix, where `N` is the count of folded rows. Grouping SHALL apply ONLY to the EventsScreen modal render path; the underlying `EventRing` ordering, the `BLEDeviceSeenEvent` data class, and the JSONL log on disk SHALL be unchanged.

Source-side dedup on `BLEDeviceSeenEvent` is correct per `identifier` — one event per privacy-rotated UUID. Apple Continuity and Microsoft CDP rotate identifiers continuously, so a single physical device (Find-My beacon, MS CDP advertiser, Huami fitness band) emits a fresh `BLEDeviceSeenEvent` on every rotation. Over a ~90-second capture in a dense office, the events modal becomes a flood of `device seen: Apple, Inc. · (anonymous)` / `Microsoft · (anonymous)` lines that drown out the events the user actually wants to see (roam, link drop, DHCP rotation, LAN host arrival).

The EventsScreen modal renderer SHALL group runs of consecutive `BLEDeviceSeenEvent` entries whose `(vendor, name_or_anonymous_label)` tuple is identical into a single rendered row with a `×N` suffix appended after the existing summary text, where `N` is the count of folded rows including the first. The timestamp displayed SHALL be the timestamp of the FIRST event in the run (earliest); a `→ HH:MM:SS` continuation marker SHALL be appended to indicate the most-recent timestamp in the run when `N ≥ 2`.

Grouping SHALL be strictly *consecutive* — any non-`BLEDeviceSeenEvent` row, OR any `BLEDeviceSeenEvent` with a different `(vendor, name_or_anonymous_label)` tuple, SHALL terminate the run. The relative ordering of heterogeneous events is preserved. No row order is rearranged to maximise grouping.

The `name_or_anonymous_label` SHALL be:
- the literal string `(anonymous)` when the event's stored device name field is `None` or empty
- the rendered `(rotating ID)` placeholder when the device name would have been substituted in the BLE list per the `bluetooth-scanning` rotating-identifier guard
- the verbatim name otherwise

Grouping SHALL apply ONLY to the EventsScreen modal render path. The underlying `EventRing` ordering, the `BLEDeviceSeenEvent` data class, and the JSONL log on disk SHALL be unchanged. Reads of the JSONL log by `diting analyze` and external consumers see every individual event as before.

Filter buckets (the `0`-`7` filter cycle defined in the prior EventsScreen requirement) SHALL apply BEFORE grouping. Switching to the `[1] roam` bucket suppresses BLE events entirely and shows no `×N` grouping for non-BLE rows. Switching back to `[5] ble` reapplies grouping over the BLE-only filtered list.

#### Scenario: Three consecutive identical Apple-anonymous BLE-seen events
- **WHEN** the modal renders an `EventRing` whose tail contains three `BLEDeviceSeenEvent`s with `(vendor="Apple, Inc.", name=None)` at `18:10:33`, `18:10:34`, `18:10:36`, followed by an unrelated `roam` event
- **THEN** the modal renders one line `18:10:33  [BLE]  device seen: Apple, Inc.  ·  (anonymous)  ×3  → 18:10:36` followed by the `[ROAM]` line in its original position

#### Scenario: Two BLE-seen events for different vendors do not fold
- **WHEN** the ring has `(Apple, Inc., None)` at `18:10:33` then `(Microsoft, None)` at `18:10:34`
- **THEN** both rows render separately with no `×N` suffix on either

#### Scenario: Non-BLE event breaks the run
- **WHEN** the ring has three identical `(Apple, Inc., None)` BLE-seen rows interleaved as `seen, seen, roam, seen`
- **THEN** the first two BLE rows render as one folded `×2` row, the `roam` renders as its own row, and the trailing BLE row renders as a standalone (no `×N`) row

#### Scenario: Rotating-ID name folds with itself
- **WHEN** the ring has two BLE-seen events with `(vendor="Apple, Inc.", name="NZ1NhvIw3H5T5cSy3kULrJ")` followed by a third with `(vendor="Apple, Inc.", name="Mc7g8sUZpL0eX2qY4Wt1Pq")` (different rotating ID per identifier)
- **THEN** both rows render under a single `(rotating ID) ×3` group, because the rendered label is `(rotating ID)` for all three — the substitution happens before equality comparison

#### Scenario: JSONL log is untouched
- **WHEN** ten identical `(Apple, Inc., None)` BLE-seen events fire over five seconds and the user is logging with `--log /tmp/diting.jsonl`
- **THEN** `/tmp/diting.jsonl` contains ten distinct `ble_device_seen` lines, one per event, each with its own timestamp — grouping is modal-only

#### Scenario: Filter to roam, then back to BLE
- **WHEN** the user presses `1` (roam filter), then `5` (BLE filter) with the same underlying ring
- **THEN** the roam filter renders only roam rows with no folding; switching to BLE recomputes folding from scratch over only the BLE rows

### Requirement: The help and basics modals SHALL document the synthesized insight/threat layer
The `?` help modal SHALL document the synthesized insight/threat layer that sits
on top of the raw event stream: an **Insights & threats** section explaining
that `[INSIGHT]` rows are operational findings (unfamiliar device cluster,
repeated disconnects, packet loss, latency-without-loss, band-steering) and
`[THREAT]` rows are defensive-security findings (evil-twin, deauth-storm,
follows-you, security-downgrade), that each device/AP carries a familiarity
class so the everyday environment is suppressed, and that identity is keyed on
authoritative signal (payload / OUI / MAC), never a spoofable name. The help
modal's Bindings list SHALL include the companion (`k`) binding, and the
`--notify` description SHALL state that note / warn / threat-level insights and
threats also notify (and forward to a paired phone), not only monitor anomalies.

The `b` basics glossary SHALL define the user-facing terms of this layer —
`Familiarity`, `INSIGHT`, `THREAT` — so the glossary's "every term diting shows"
promise holds once those rows appear.

All added / changed help + glossary strings SHALL carry a matching ZH catalog
entry (EN↔ZH parity), with no English fall-through in ZH mode.

#### Scenario: User opens help to understand an INSIGHT row
- **WHEN** the user presses `?` after seeing an `[INSIGHT]` or `[THREAT]` row in the events modal
- **THEN** the help modal's Insights & threats section explains what those rows mean, lists the companion `k` binding, and the `--notify` text covers the TUI insight/threat path

#### Scenario: User opens basics to define a glossary term
- **WHEN** the user presses `b`
- **THEN** the glossary defines `Familiarity`, `INSIGHT`, and `THREAT`

#### Scenario: Chinese reader sees translated insight/threat docs
- **WHEN** the interface language is ZH and the user opens help or basics
- **THEN** the Insights & threats content renders in Chinese with no English fall-through

### Requirement: Event-consumer workers SHALL tolerate screen teardown
The App's event-consumer workers SHALL absorb a `NoMatches` query failure
by ending the worker quietly instead of crashing the app — this covers all
five consumers (Wi-Fi poller, BLE, latency, Bonjour, LAN inventory).
Rationale: the fixed panels never unmount in a running app (view cycling
only toggles `display`), so `NoMatches` inside a consumer can only occur
when shutdown has already unmounted the screen's children while the worker
drains its last queued events — a race observed in CI's test context. Any
other exception SHALL still propagate so genuine bugs keep failing loudly.

#### Scenario: Late event after teardown ends the worker quietly
- **WHEN** a consumer worker processes a queued event after the screen's panels have been unmounted and a panel query raises `NoMatches`
- **THEN** the worker ends without raising and the app shutdown completes cleanly

#### Scenario: Other exceptions still propagate
- **WHEN** a consumer coroutine raises any exception other than `NoMatches`
- **THEN** the exception propagates unchanged (the worker fails loudly)

### Requirement: Event rows SHALL render display-alias vendor names
BLE event rows (seen / left, strip and modal) SHALL render the resolved
vendor through the same display-alias map the BLE list and the census fold
use, so one device never shows two names across surfaces (list `Huami` vs
event `Anhui Huami Information Technology Co., Ltd.`). After alias
resolution the vendor label SHALL be capped to a fixed cell budget with a
visible trailing ellipsis when it overflows — matching the list's
vendor-cell discipline, so an unaliased long-tail IEEE registrant string
(e.g. `Qualcomm Technologies International, Ltd. (QTIL)`) does not render
at full length and dominate the event line. The cap is truncate-only (no
trailing padding, since the event line is free-flow, not a fixed column).
The `(anonymous)` / `(unknown)` fallbacks are unaffected.

#### Scenario: Aliased vendor in an event row
- **WHEN** a BLE seen event carries vendor `Anhui Huami Information Technology Co., Ltd.`
- **THEN** the rendered row reads `Huami  ·  <label>` — same vendor text as the BLE list row for that device

#### Scenario: Unaliased long vendor is capped, not passed through
- **WHEN** a BLE seen event carries a vendor with no alias entry whose length exceeds the cap (e.g. `Qualcomm Technologies International, Ltd. (QTIL)`)
- **THEN** the rendered vendor is truncated to the cap with a trailing `…`, not shown at full length

#### Scenario: Short unaliased vendor is unchanged
- **WHEN** a BLE seen event carries an unaliased vendor within the cap (e.g. `Ericsson AB`)
- **THEN** the rendered vendor is the string unchanged, with no ellipsis and no trailing padding

### Requirement: The events modal SHALL order rows newest-first by event timestamp
The EventsScreen modal SHALL order its rows by event timestamp (newest
first, stable for equal timestamps) rather than raw ring order. Rationale:
presence-gated anonymous BLE adverts deliberately carry their first-observed
timestamp but emit at gate-clear while named devices emit instantly, so
emission order interleaves timestamps and the modal reads as disorder. The
JSONL log and the bottom strip keep emission order — the first-seen
timestamp semantics documented in the BLE poller are unchanged.

#### Scenario: Gated and instant events interleave
- **WHEN** the ring holds (in emission order) events stamped 18:54:09, 18:54:15, 18:54:09, 18:54:18
- **THEN** the modal renders them 18:54:18, 18:54:15, 18:54:09, 18:54:09 — monotonically non-increasing

#### Scenario: Filtering still applies before grouping
- **WHEN** a filter bucket is active
- **THEN** the timestamp ordering applies within the filtered set and the duplicate-grouping / census folding operate on the ordered rows

### Requirement: Help modal rows SHALL separate the key/label from its description

Help modal rows SHALL render at least one space between a row's key/label and
its description, regardless of the label's length — panel labels like `Events`
and key bindings like `enter / i` included. A label whose width meets or exceeds
the label column SHALL NOT abut its description (no merged words such as
`Eventsstrip` or `enter / iinspect`).

#### Scenario: A label that fills the column still has a gap
- **WHEN** the help modal renders a label that is exactly the label-column width (`Events`) or wider (`enter / i`)
- **THEN** the label and its description are separated by whitespace — the rendered text contains `Events strip…` and `enter / i inspect…`, never `Eventsstrip` or `enter / iinspect`

### Requirement: Default-screen keybindings SHALL be disabled while any modal screen is active
`DitingApp.check_action()` SHALL return `False` for default-screen inspection, zoom, and modal-launch actions (`inspect_selected`, `toggle_zoom`, `unzoom`, `reroam`, `toggle_view`, `cycle_sort`, `rescan`, `toggle_pause`, `open_lan_probe_consent`, `show_events`, `show_help`, `show_basics`, `show_companion`) whenever `self.screen is not self.screen_stack[0]`, so `priority=True` `enter`/`i` never hijacks `EventsScreen` or stacks duplicate modals. `select_prev` and `select_next` (`up`/`down`) SHALL remain active on the four live-tracking detail modals (`WifiDetailScreen`, `BLEDetailScreen`, `BonjourDetailScreen`, `LANDetailScreen`) and SHALL return `False` on all other modals (`HelpScreen`, `BasicsScreen`, `EventsScreen`, etc.) so scrollable modals receive arrow keys.

#### Scenario: Pressing i inside a detail modal does not stack another modal
- **WHEN** a detail modal is open on top of the main screen and the user presses `i` or `enter`
- **THEN** `DitingApp.check_action("inspect_selected", ())` returns `False` and no second modal is pushed

#### Scenario: Up and down keys reach an active modal instead of moving main-screen selection
- **WHEN** `HelpScreen`, `BasicsScreen`, or `EventsScreen` is open and the user presses `up` or `down`
- **THEN** `DitingApp.check_action("select_prev", ())` and `check_action("select_next", ())` return `False`, leaving scrolling to the modal

### Requirement: Splash Tier B truncation SHALL be cell-width-aware and Tier A SHALL NOT sleep artificially per step
`_render_narrow_status` SHALL truncate status lines using terminal display cell width (`fit_cells` / `cell_len`) rather than Python `len()`, preventing wide CJK characters from wrapping narrow panes. `_run_tier_a` SHALL advance immediately after each startup step completes rather than sleeping a fixed interval per step.

#### Scenario: Narrow CJK splash line stays within terminal cell width
- **WHEN** Tier B renders a Chinese startup label wider than a 20-column console
- **THEN** the rendered line (excluding `\r`) fits within 20 display cells without wrapping

### Requirement: Unified list-panel keyboard auto-scroll and hidden-panel redraw skip
All four tabbed list panels (`ScanPanel`, `BLEPanel`, `BonjourPanel`, `LANPanel`) SHALL inherit from `BaseListPanel`, automatically scrolling the viewport (`scroll_to(y=..., animate=False)`) whenever keyboard navigation moves the highlighted row outside the visible window without resetting manual scroll on unchanged background refreshes. Hidden list panels (`display == False`) SHALL skip `Static.update()` redraws during background polling and repaint immediately upon becoming visible.

#### Scenario: Keyboard selection follows highlight across viewport edge
- **WHEN** the selection key on a `BaseListPanel` moves to a row below or above the current scroll window
- **THEN** `scroll_selection_into_view()` calls `scroll_to(y=..., animate=False)` to bring that row into view, and a subsequent refresh with the same selection key does not call `scroll_to` again

#### Scenario: Hidden panel skips redraw while another view is active
- **WHEN** `_refresh_scan_panel()` / `_refresh_ble_panel()` / `_refresh_mdns_panel()` / `_refresh_lan_panel()` runs while the target panel has `display == False`
- **THEN** the panel skips its `update_*` redraw until switched into view

### Requirement: Connection panel spacing, conditional Tx/Max footnote, and chronological BLE event grouping

The TUI SHALL keep visible whitespace between labels and values in `ConnectionPanel`, hide the Tx/Max divergence footnote when the Max value itself is hidden, prevent backwards timestamps in collapsed BLE event runs, and keep launch-window BLE devices folded cleanly without splitting across bonded peripherals.

#### Scenario: `IP / Router` label does not collide with IPv4 text
- **WHEN** `ConnectionPanel` renders an IPv4 address and router IP in English
- **THEN** at least two space cells separate `IP / Router` from the IPv4 address

#### Scenario: Divergence footnote is suppressed when Max is hidden
- **WHEN** `Connection.tx_rate_mbps > Connection.max_link_speed_mbps` so Max is omitted from the `Tx / Max` row
- **THEN** `ConnectionPanel` does not render the `* Tx and Max use different CoreWLAN APIs and may diverge.` footnote

#### Scenario: Run-length-encoded BLE events never render backwards timestamps
- **WHEN** consecutive `BLEDeviceSeenEvent`s arrive with out-of-order `first_seen` timestamps
- **THEN** `_group_consecutive_ble_seen` selects the minimum timestamp as earliest and maximum timestamp as latest, and omits `→ HH:MM:SS` when both fall in the same second

#### Scenario: BLE diagnostics `Closest` surfaces decoded class/type for unnamed devices
- **WHEN** the closest advertising BLE device has `name=None`, `vendor="Apple, Inc."`, and `device_class="iPhone"`
- **THEN** `_ble_closest_line` displays `iPhone (Apple, Inc.)` rather than bare `Apple, Inc.`

### Requirement: Bonjour by-host selection and inspect consistency
In `by-host` sort mode, the Bonjour panel's row selection, mouse click handling, keyboard navigation, stale-selection pruning, and detail inspect lookup SHALL use the same normalized host keys as `_bonjour_by_host_rows()`, and toggling sort mode SHALL reset any stale selection key from the previous mode.

#### Scenario: Clicking or navigating a Bonjour host row in by-host mode
- **WHEN** the Bonjour panel is in `by-host` mode with a host advertising multiple services
- **THEN** `_bonjour_ordered_keys()` returns the normalized host keys matching rendered rows, `_bonjour_set_selected(host_key)` preserves and highlights that host row, and `_bonjour_lookup(host_key)` resolves its freshest service member for `BonjourDetailScreen`

### Requirement: Companion modal and Wi-Fi join lifecycle safety
`CompanionScreen` SHALL guard concurrent presence polls and unmounted renders, always clear `_camera_busy` on completion or error, dispatch remote channel cleanup via managed app workers, stop companion flush/camera timers when unpaired, and clear the `(joining…)` Wi-Fi detail annotation immediately on successful association.

#### Scenario: Camera toggle finishes after CompanionScreen is dismissed
- **WHEN** `action_toggle_camera()` awaits the helper grant and the user dismisses `CompanionScreen` before it returns
- **THEN** `_camera_busy` is reset in `finally` and `_refresh()` returns without raising `NoMatches`

#### Scenario: Unpairing stops background companion timers
- **WHEN** `_reload_companion()` observes no active pairing (`sink is None`)
- **THEN** `_companion_flush_timer` and `_camera_timer` are stopped and cleared

### Requirement: 6 GHz band classification and CJK cell-width alignment
Band bucketing and channel load scoring SHALL prefer explicit `channel_band` metadata (`6 GHz` -> `6G`) over channel-number heuristics, and all TUI rows with localized or CJK text SHALL size columns using terminal display cells (`fit_cells`, `pad_cells`, `cell_len`).

#### Scenario: 6 GHz AP on overlapping channel number
- **WHEN** a `ScanResult` or `Connection` reports `channel=5, channel_band="6 GHz"`
- **THEN** `_band_bucket()` returns `"6G"`, `_channel_load()` does not mix it with `2.4 GHz` channel 5 APs, and `_scan_line()` displays `6G`

### Requirement: Single consolidated session-start census and chronological EventsPanel
`_fold_at_launch_census()` SHALL combine all `at_launch` BLE-seen groups into a single `session start` census row when two or more exist, and `EventsPanel` SHALL render events in non-decreasing timestamp order even when backdated presence-gated BLE events arrive late.

#### Scenario: Interleaved at-launch and mid-session BLE events
- **WHEN** `at_launch=True` BLE events are separated in timestamp order by `at_launch=False` events
- **THEN** `_fold_at_launch_census()` emits exactly one `_CensusFold` summarizing all `at_launch` devices rather than multiple fragmented `session start` rows

### Requirement: Accurate rotating-ID detection, unified Apple vendor, and detail polish
`_looks_like_rotating_id()` SHALL NOT mask vendor-prefixed hardware names such as `BOE_d49e3b416bd9`, `_BLE_VENDOR_DISPLAY` SHALL unify `"Apple Inc."` with `"Apple, Inc."`, `BLEDetailScreen` SHALL localize `type` and `device_class`, LAN diagnostics SHALL render singular `1 host`, and `LANDetailScreen` SHALL omit a redundant `vendor_raw` continuation line when it only adds a trivial corporate suffix to `vendor`.

#### Scenario: Hardware MAC-suffixed name is preserved
- **WHEN** a BLE device advertises `name="BOE_d49e3b416bd9"`
- **THEN** `_looks_like_rotating_id("BOE_d49e3b416bd9")` returns `False` and the TUI renders the real name instead of `(rotating ID)`

### Requirement: TUI BLE warm-up and Bonjour peer vendor inheritance
`DiagnosticsPanel.update_environment_ble()` SHALL display a warm-up message when `permission_state` is `"unknown"` instead of claiming permission is missing, and `BonjourPanel` SHALL borrow known vendors across sibling services announcing the same normalized host.

#### Scenario: Same-host SSH service inherits sibling Apple vendor
- **WHEN** a host announces both an `Apple, Inc.` AirPlay service and an `SSH` service with `vendor=None`
- **THEN** the `SSH` row displays `Apple, Inc.` instead of `(unknown)`

### Requirement: Footer sort action SHALL be scoped to sortable views and adapt to narrow widths
`GroupedFooter` SHALL only display `s Sort` on views that support sorting (`wifi` and `mdns`), and `DitingApp.check_action` SHALL disable `cycle_sort` on `ble` and `lan`. On narrow viewports (`width < 126`), `GroupedFooter` SHALL use compact spacing so right-hand info bindings remain visible.

#### Scenario: User switches to BLE or LAN view
- **WHEN** the active TUI view is `ble` or `lan`
- **THEN** `GroupedFooter` omits `s Sort` and pressing `s` does not mutate Wi-Fi sort state

### Requirement: Companion modal SHALL require confirmation for destructive actions and honour muted mode
In `CompanionScreen`, pressing `u` (unpair) or `r` (re-pair) once SHALL arm a transient confirmation prompt rather than deleting the remote channel immediately; pressing the same key a second time confirms, and any other key cancels. When `DITING_COMPANION=0`, the presence line SHALL indicate that companion forwarding is muted instead of remaining stuck on `"checking…"`.

#### Scenario: Stray single press of unpair in CompanionScreen
- **WHEN** the user presses `u` once in `CompanionScreen`
- **THEN** the pairing state is preserved and the footer prompts for a second `u` press to confirm

### Requirement: Detail modals SHALL advertise row-stepping and scroll keys
`WifiDetailScreen`, `BLEDetailScreen`, `BonjourDetailScreen`, and `LANDetailScreen` footers SHALL display `↑/↓` row-stepping and `PgUp/PgDn` scrolling hints alongside `Esc / i to close`.

#### Scenario: Opening a detail modal
- **WHEN** any entity detail modal renders its footer
- **THEN** the footer includes both row-stepping (`↑/↓`) and scroll (`PgUp/PgDn`) hints

### Requirement: The TUI SHALL keep the list panel visible and rows single-line on 80x24 terminals
On terminals shorter than 38 rows (including 80x24), the TUI SHALL apply compact vertical caps to `ConnectionPanel`, `EnvironmentPanel`, and `EventsPanel` while keeping `BaseListPanel` at least 5 rows tall. Table headers and rows across Wi-Fi, BLE, Bonjour, and LAN SHALL render with `no_wrap=True, overflow="crop"` so narrow terminals preserve 1:1 line-to-row click and scroll geometry. `GroupedFooter` SHALL render an ultra-compact tier below 100 columns so `? Help` remains visible at 80 columns. Help and Basics modals SHALL accurately document `DITING_LATENCY_WAN_TARGET`, multi-view `s` sort, and `1–8 / 0` event filters with dividers that do not wrap at 80 columns.

#### Scenario: 80x24 viewport keeps list panel and Help footer visible
- **WHEN** `DitingApp` mounts on an 80x24 terminal
- **THEN** `ScanPanel` has height `>= 5` and `GroupedFooter` fits core bindings including `?` within 80 cells

### Requirement: Detail modals SHALL reset scroll position and refresh live context on arrow-key stepping
When `sync_to_app_selection()` advances `BLEDetailScreen`, `WifiDetailScreen`, `BonjourDetailScreen`, or `LANDetailScreen` to another row, the modal SHALL scroll its body container back to `y=0`, and `WifiDetailScreen` SHALL refresh `_latest_scan` from `app._cached_scan`.

#### Scenario: Stepping to next device resets modal scroll to top
- **WHEN** a user scrolls down inside a detail modal and presses `↓`
- **THEN** the newly displayed device starts scrolled to `y=0`

### Requirement: Live polling refreshes SHALL NOT reset detail-modal scroll position for the same inspected item
`sync_to_app_selection()` across `BLEDetailScreen`, `WifiDetailScreen`, `BonjourDetailScreen`, and `LANDetailScreen` SHALL reset `#*-detail-scroll` to `y=0` ONLY when the inspected row identity changes. Background BLE and LAN snapshot ticks SHALL scope `_sync_open_detail_modal()` to their corresponding modal class. `BLEDetailScreen._section_decoded()` SHALL always leave whitespace between decoded field keys and values.

#### Scenario: Background BLE refresh preserves scroll offset on the same device
- **WHEN** a user scrolls down inside `BLEDetailScreen` and a periodic BLE snapshot refreshes the same device
- **THEN** the modal body updates while keeping `scroll_y` unchanged, and only resets to `y=0` when stepping to a different device

### Requirement: TUI SHALL survive network changes, update compact layout on resize, drain transitions while paused, and handle view-local rescan and event strips cleanly
`DitingApp._fire_network_change()` SHALL read `self._familiarity_store` (never nonexistent `_familiarity`), append `NetworkChangeEvent` to `EventsPanel`, and be error-isolated inside `_consume_latency_events()`. `DitingApp` SHALL override `_on_resize()` to update `-short-screen` on `self.screen_stack[0]`. While paused (`self._paused`), BLE/mDNS/LAN consumers SHALL drain and discard pending transitions (backed by bounded `deque(maxlen=2000)` queues in each poller). Pressing `r` on the Bonjour view SHALL trigger `send_meta_query()` with feedback rather than rescanning Wi-Fi, and pressing `r` on LAN SHALL not fall through to Wi-Fi while the LAN poller initializes. `_link_target_text("WAN", ...)` SHALL render `t("WAN unreachable")` without duplicating `"WAN "`. `_channel_hint()` SHALL match AP presence within the requested band. `BonjourDetailScreen.sync_to_app_selection()` SHALL refresh `_latest_mdns`, `_latest_ble`, and `_latest_connection`. `LANProbeConsentScreen._refresh_footer()` SHALL reschedule if invoked before the cooldown elapses. `EventsPanel` SHALL cap its retained strip to 200 rows and preserve scroll position when scrolled up during out-of-order inserts.

#### Scenario: Network change with active BLE devices updates ThreatEngine and EventsPanel without error
- **WHEN** `DitingApp._fire_network_change()` runs while `_latest_ble` is populated and `_familiarity_store` is attached
- **THEN** active BLE payloads are classified via `_familiarity_store` and delivered to `ThreatEngine`, `NetworkChangeEvent` is written to `EventsPanel`, and no `AttributeError` is raised

#### Scenario: Terminal resize toggles -short-screen on the root screen
- **WHEN** the terminal resizes across the 38-row threshold
- **THEN** `self.screen_stack[0]` updates `-short-screen` accordingly

#### Scenario: WAN outage renders a single WAN unreachable label
- **WHEN** `_link_target_text("WAN", agg)` formats a 100% loss aggregate with `rtt_ms=None`
- **THEN** the rendered text is `WAN unreachable` (or `WAN 不可达` in ZH), never `WAN WAN unreachable`

### Requirement: Live TUI launch SHALL pre-seed the events ring from recent daemon event history
When `diting` launches the interactive TUI in live mode and `~/.diting/logs/daemon-events.jsonl` contains recent canonical events, the TUI SHALL pre-seed its in-memory `EventRing` with bounded recent high-signal events in chronological order so opening the Events view (`e`) reflects recent background daemon activity immediately.

#### Scenario: Opening Events modal right after launching TUI
- **WHEN** `diting daemon` has recorded recent roam and LAN host transitions in `daemon-events.jsonl` and the user launches `diting` TUI and presses `e`
- **THEN** those recent daemon events appear immediately in the Events modal prior to new live-session events
