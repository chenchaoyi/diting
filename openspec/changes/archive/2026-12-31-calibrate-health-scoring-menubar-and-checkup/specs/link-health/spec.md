## ADDED Requirements

### Requirement: Gateway ICMP and WAN TCP probes SHALL use BSD-bounded flags and guard against OS scheduler stalls
When `LatencyPoller` uses macOS `/sbin/ping`, it SHALL pass `["-n", "-c", "1", "-i", "0.1", "-W", "1000", "-t", "1", ip]` so `-t` bounds total ping wall time to 1 second without reverse-DNS lookups, and pass `["-n", "-c", "1", "-i", "0.1", ip]` for `/sbin/ping6`. In `LatencyPoller._tcp_probe_once`, if `sock.connect()` succeeds but userland elapsed time exceeds `1.25 * timeout_s`, the poller SHALL record the target as reachable (`lost=False`) while discarding the scheduler-inflated RTT sample (`rtt_ms=None`) so OS thread starvation never fabricates multi-second network RTT spikes.

#### Scenario: Scheduler delay after successful TCP handshake does not trigger a latency spike
- **WHEN** `sock.connect()` to WAN TCP/53 succeeds on a `1.0s`-timeout socket but thread wake-up delays elapsed monotonic time to `4.5s`
- **THEN** `_tcp_probe_once` returns `LatencySample(rtt_ms=None, lost=False)` and `detect_latency_spike()` does not fire

### Requirement: Outage tracking SHALL suppress router ICMP CoPP drops when WAN transit is healthy and discard sleep/suspend gaps
`OutageTracker` SHALL suppress opening `"router"` `OutageRecord` episodes (and `CaptureEngine` / `DitingApp` SHALL suppress `"router"` `loss_burst` alerts) while `"wan"` probes succeeded within the trailing 5 seconds with zero consecutive WAN losses, while still recording `"router"` outages normally when `"wan"` is unconfigured or failing. When wall-clock vs monotonic drift (`(dt_wall - dt_mono) > 5.0s`) or an inter-sample monotonic stall (`> 20.0s`) indicates system sleep or process suspend, `OutageTracker` SHALL clear in-flight active outages and loss streaks without recording sleep as downtime and arm a `12.0s` post-wake re-association grace window.

#### Scenario: Router drops ICMP echoes while WAN TCP/53 succeeds
- **WHEN** `"wan"` probes succeed every second while `"router"` drops 10 consecutive ICMP echoes due to router CoPP rate-limiting
- **THEN** `OutageTracker` records zero `"router"` outages and emits zero `"router"` `loss_burst` events

#### Scenario: Mac lid-close sleep and wake re-association
- **WHEN** an active probe loop resumes with `dt_wall = 3600s` and `dt_mono = 0.2s` followed by `8s` of post-wake Wi-Fi re-association drops
- **THEN** pre-sleep in-flight streaks are discarded and zero outage downtime is billed for the sleep or `12s` wake grace window
