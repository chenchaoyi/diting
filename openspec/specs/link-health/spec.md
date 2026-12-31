# link-health Specification

## Purpose

Defines the contract for active link probing — how diting measures
gateway / WAN reachability, latency, jitter, and loss bursts on the
user's current Wi-Fi connection. The events ring, the analyzer, and
the JSONL log all consume the same aggregates this capability
produces.

## Requirements

### Requirement: Probes SHALL hit the gateway via ICMP and the WAN via TCP/53
The poller SHALL run two parallel probe streams:

- **Gateway**: ICMP echo against the local gateway IP discovered from
  the Connection (e.g. `192.168.1.1`). Default cadence 1 s.
- **WAN**: TCP SYN against port 53 of the first non-gateway DNS server
  the system has configured. Default cadence 1 s.

ICMP requires no privileges on macOS; TCP/53 sidesteps the home-network
case where the gateway IS the only DNS server (in which case WAN
probing is silently skipped, see below).

#### Scenario: Standard home network
- **WHEN** the user is on a router at 192.168.1.1 with DNS 8.8.8.8
- **THEN** the poller pings 192.168.1.1 (ICMP) and probes 8.8.8.8:53 (TCP) once per second each

#### Scenario: Captive portal / no DNS
- **WHEN** SCDynamicStore returns no DNS addresses
- **THEN** WAN probing is skipped, the diagnostics row shows `WAN n/a`, and gateway probing continues

#### Scenario: DNS == gateway
- **WHEN** the only configured DNS address equals the gateway IP
- **THEN** WAN probing is skipped with reason "dns_eq_gateway", and the row shows `WAN n/a (DNS == gateway)`

### Requirement: Aggregates SHALL be computed over a rolling 60 s window
For each probe target the poller SHALL maintain a rolling window of
samples and produce a `LatencyAggregate` containing: median RTT
(`rtt_ms`), MAD jitter (`jitter_ms`), loss percentage (`loss_pct`,
0..100), sample count, target_ip, target label. The window SHALL
be 60 s by default. Stale samples SHALL be evicted by monotonic clock,
not wall clock — the poller SHALL not break across NTP adjustments
or sleep/wake cycles.

#### Scenario: Steady-state probing
- **WHEN** the user has been associated for 5 min with normal latency
- **THEN** the diagnostics row shows `Router 5 ms · 0% loss · WAN 16 ms · 0% loss · jitter 2 ms`

#### Scenario: Sleep/wake
- **WHEN** the Mac sleeps for 30 min and wakes
- **THEN** stale samples are correctly evicted by monotonic clock; the diagnostics row does not briefly show ancient pre-sleep latencies

### Requirement: Network change SHALL force a complete probe reset
The poller SHALL detect a network change via `NetworkChangeEvent`
(emitted whenever the gateway IP differs from the previous tick),
reset both probe targets, evict the in-flight sample buffer, and
re-resolve gateway / DNS from the new connection. The poller SHALL
NOT continue pinging the old gateway from the new network.

#### Scenario: Roam from home Wi-Fi to office Wi-Fi
- **WHEN** the user changes networks and `Connection.bssid` updates
- **THEN** the poller emits a `NetworkChangeEvent`, immediately resets gateway+WAN probes against the new `IP / Router` row, and the diagnostics latency briefly shows "…" before the first new sample arrives

### Requirement: Loss bursts and latency spikes SHALL fire as discrete events
The poller SHALL emit:

- `latency_spike`: when a single RTT sample exceeds 200 ms (gateway)
  or 500 ms (WAN)
- `loss_burst`: when ≥ 50 % of the rolling window's samples are lost
- `gateway_unreachable`: when 100 % of samples in the window failed
  for at least 10 consecutive seconds

These events feed the unified events ring, get logged to JSONL when a
log path is configured, and surface in the events strip footer.

#### Scenario: Brief gateway hiccup
- **WHEN** RTT spikes from 5 ms to 350 ms for one sample then recovers
- **THEN** one `latency_spike` event fires, gets timestamped, and shows in the events strip

#### Scenario: Cable yanked from router
- **WHEN** the gateway is unreachable for 15 seconds
- **THEN** a `gateway_unreachable` event fires and the link diagnostic row shows `WAN unreachable` in red

### Requirement: WAN-only outages SHALL be distinguishable from full link loss
Loss / spike events SHALL carry a `target` field (`gateway` or `wan`)
so consumers can tell "internet is broken but the AP is fine" apart
from "the AP itself is down". The diagnostics row SHALL render WAN
red separately from gateway red.

#### Scenario: ISP outage
- **WHEN** gateway probes succeed but WAN probes fail for 20 s
- **THEN** the row reads `Router 5 ms · 0% loss · WAN unreachable · jitter 2 ms`, with only WAN in red

### Requirement: LatencyPoller SHALL enqueue the recorded LatencySample so spike detection fires reliably
`LatencyPoller._record()` SHALL return the `mono`-stamped `LatencySample` stored in `_history`, and `_probe_loop()` SHALL enqueue that exact recorded sample. Downstream consumers (`CaptureEngine`, `DitingApp`) SHALL compare the detected spike against the sample by value equality (`spike == sample`) so `latency_spike` events are never silently dropped due to object-identity mismatch.

#### Scenario: Recorded spike sample matches detect_latency_spike output
- **WHEN** a latency sample recorded by `LatencyPoller._record()` triggers `detect_latency_spike(history)`
- **THEN** the enqueued sample equals the returned spike and emits a `LatencySpikeEvent`

### Requirement: Latency probing SHALL avoid IPv6-to-IPv4 ping mismatches
`_resolve_dns_anchor()` SHALL prefer IPv4 DNS server addresses when auto-detecting the WAN anchor so `/sbin/ping` does not fail 100% against an IPv6 DNS server on dual-stack networks. When an explicit IPv6 target is configured and the default `/sbin/ping` binary is used, `LatencyPoller` SHALL invoke `/sbin/ping6` with IPv6-compatible flags.

#### Scenario: Dual-stack DNS prefers IPv4 anchor
- **WHEN** system DNS servers list an IPv6 address first and an IPv4 address second
- **THEN** `_resolve_dns_anchor()` returns the IPv4 address

### Requirement: LatencyPoller SHALL offload DNS resolution off the event loop and clear WAN history on IP change
`LatencyPoller._probe_loop()` SHALL offload periodic DNS resolution via `run_daemon()`, compute `wan_skipped_reason` from that single resolution pass, and clear `_history["wan"]` whenever the resolved WAN IP changes.

#### Scenario: WAN IP change resets WAN latency history
- **WHEN** `LatencyPoller` resolves a new WAN target IP on refresh
- **THEN** prior RTT samples from the previous WAN IP are cleared from `_history["wan"]`

### Requirement: WAN history reset SHALL be safe during concurrent aggregation
When `LatencyPoller._resolve_and_update_wan()` detects a WAN target IP change on a daemon worker thread, it SHALL replace `self._history["wan"]` with a fresh `deque()` rather than mutating the existing `deque` in place, preventing `RuntimeError: deque mutated during iteration` during concurrent `aggregate("wan")` reads.

#### Scenario: Concurrent aggregate during WAN IP transition does not raise
- **WHEN** `aggregate("wan")` iterates the prior history deque while `_resolve_and_update_wan()` swaps to a new WAN IP
- **THEN** the prior deque is untouched and `self._history["wan"]` points to a fresh empty deque

### Requirement: OutageTracker SHALL log sustained connectivity outages and expose them via CLI
`OutageTracker` SHALL detect sustained gateway/WAN loss bursts (default 3
consecutive lost samples) and Wi-Fi disassociations, record each outage
interval on recovery (start, end, duration, target, cause, peak loss %,
optional SSID/gateway) to a bounded `0600` JSONL log (`diting-outages.jsonl`),
and ignore isolated single-packet drops. `diting outages [--json] [--days N]`
SHALL report outage history and uptime statistics.

#### Scenario: Single dropped packet does not log an outage, sustained burst does
- **WHEN** one lost WAN sample is followed by a reply, and later three consecutive lost WAN samples are followed by a reply
- **THEN** the isolated single drop is ignored while the sustained burst logs one outage record with start/end/duration returned by `diting outages --json`

### Requirement: Gateway ICMP and WAN TCP probes SHALL use BSD-bounded flags and guard against OS scheduler stalls
When `LatencyPoller` uses macOS `/sbin/ping`, it SHALL pass `["-n", "-c", "1", "-i", "0.1", "-W", "1000", "-t", "1", ip]` so `-t` bounds total ping wall time to 1 second without reverse-DNS lookups, and pass `["-n", "-c", "1", "-i", "0.1", ip]` for `/sbin/ping6`. In `LatencyPoller._tcp_probe_once`, if `sock.connect()` succeeds but userland elapsed time exceeds `1.25 * timeout_s`, the poller SHALL record the target as reachable (`lost=False`) while discarding the scheduler-inflated RTT sample (`rtt_ms=None`) so OS thread starvation never fabricates multi-second network RTT spikes.

#### Scenario: Scheduler delay after successful TCP handshake does not trigger a latency spike
- **WHEN** `sock.connect()` to WAN TCP/53 succeeds on a `1.0s`-timeout socket but thread wake-up delays elapsed monotonic time to `4.5s`
- **THEN** `_tcp_probe_once` returns `LatencySample(rtt_ms=None, lost=False)` and `detect_latency_spike()` does not fire

### Requirement: Outage tracking SHALL suppress router ICMP CoPP drops when WAN transit is healthy and discard sleep/suspend gaps
`OutageTracker` SHALL suppress opening `"router"` `OutageRecord` episodes (and `CaptureEngine` / `DitingApp` SHALL suppress `"router"` `loss_burst` alerts) while `"wan"` probes succeeded within the trailing 8 seconds and `"wan"` is not in an active outage (`_consec_losses["wan"] < loss_threshold`), while still recording `"router"` outages normally when `"wan"` is unconfigured or in outage. `build_weekly_report()` SHALL exclude isolated short (`< 30s`) `"router"` `loss_burst` records that have zero overlapping `"wan"` or `"wifi"` outages, compute `uptime_pct` over the same monitored observation span as `score`, and ensure multi-day overall `score` remains bounded consistently with monitored `daily_scores` (never scoring below `min(daily_scores)`). When wall-clock vs monotonic drift (`(dt_wall - dt_mono) > 5.0s`) or an inter-sample monotonic stall (`> 20.0s`) indicates system sleep or process suspend, `OutageTracker` SHALL clear in-flight active outages and loss streaks without recording sleep as downtime and arm a `12.0s` post-wake re-association grace window.

#### Scenario: Router drops ICMP echoes while WAN TCP/53 succeeds
- **WHEN** `"wan"` probes succeed every second while `"router"` drops 10 consecutive ICMP echoes due to router CoPP rate-limiting
- **THEN** `OutageTracker` records zero `"router"` outages and emits zero `"router"` `loss_burst` events

#### Scenario: Router drops ICMP echoes while WAN TCP/53 succeeds with single-packet jitter
- **WHEN** `"wan"` succeeds within the trailing 8 seconds (including at most 1 transient lost WAN sample below `loss_threshold`) while `"router"` drops 10 consecutive ICMP echoes due to router CoPP rate-limiting
- **THEN** `OutageTracker` records zero `"router"` outages and emits zero `"router"` `loss_burst` events

#### Scenario: Multi-day weekly report score stays consistent with monitored daily scores and ignores isolated CoPP blips
- **WHEN** Day 1 has historical isolated `< 30s` `"router"` `loss_burst` blips with zero `"wan"`/`"wifi"` outages and Day 2 has 20 latency spikes across a 24h monitored span
- **THEN** `build_weekly_report()` excludes isolated CoPP blips from data-plane downtime, aligns `uptime_pct` with the monitored span, and never computes an overall `score` lower than `min(daily_scores)`

#### Scenario: Mac lid-close sleep and wake re-association
- **WHEN** an active probe loop resumes with `dt_wall = 3600s` and `dt_mono = 0.2s` followed by `8s` of post-wake Wi-Fi re-association drops
- **THEN** pre-sleep in-flight streaks are discarded and zero outage downtime is billed for the sleep or `12s` wake grace window

### Requirement: Multi-Day Outage Retention and Cross-Midnight Daily Bucketing

`OutageStore.read_recent()` SHALL retain any outage whose `ended_at` falls on or after the rolling window cutoff, and `build_weekly_report()` SHALL attribute downtime from cross-midnight outages across every calendar day overlapped by the outage interval.

#### Scenario: Overnight outage splits downtime across both calendar days

- **WHEN** an outage starts at `23:30` local time on Day 1 and recovers at `02:30` local time on Day 2
- **THEN** Day 1's daily bucket records `1800s` of downtime and Day 2's daily bucket records `9000s` of downtime rather than `0s`

### Requirement: Link health and outage attribution SHALL stop gateway probing on unrouted or unassociated AWDL radio states and fence outages across network changes
`MacOSWiFiBackend.get_connection()` and `diting-app connection` SHALL treat an interface whose CoreWLAN `wlanChannel()` is non-null solely due to idle AWDL/scan tuning (`activePHYMode == 0`, `rssi == 0`, no SSID, no BSSID, no transmit rate, no IPv4 address, and no default router) as unassociated (`None` / `"associated": false`), while continuing to report associated for TCC-redacted links that carry live PHY, RSSI, or IPv4 routing signals. `CaptureEngine` and `DitingApp` SHALL stop `LatencyPoller` immediately whenever `router_ip` becomes `None` or changes, and `OutageTracker` SHALL discard or fence in-flight `router`/`wan` loss streaks across network changes (`observe_network_change`) and clamp unprobed sample gaps (`> 15 s` between consecutive probe ticks) rather than closing a previous network's loss streak against a newly joined gateway. In 7-day weekly health scoring, isolated `router` `loss_burst` records with zero overlapping `wan` or `wifi` outage that are either brief CoPP blips (`< 30 s`) or sustained unassociated/stealth intervals (`> 300 s`) SHALL NOT penalize data-plane connectivity scores.

#### Scenario: Leaving office Wi-Fi into a 45-minute unrouted commute does not create a phantom router outage on home Wi-Fi arrival
- **WHEN** a Mac leaves office gateway `11.10.128.1`, spends 45 minutes unrouted (`router_ip=None`, idle AWDL channel), and then associates to home gateway `192.168.124.1`
- **THEN** `LatencyPoller` stops probing `11.10.128.1` as soon as `router_ip` becomes `None`, `OutageTracker.observe_network_change()` discards any stale office router/WAN streak, and the first ping reply from `192.168.124.1` emits zero `2706s` router `OutageRecord`
