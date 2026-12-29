# analyze Specification

## Purpose

Defines the `diting analyze <log.jsonl>` post-processor — what
shape the report takes, which heuristics fire on which patterns,
and how it stays a pure rule-based tool (no LLM, no network calls).
Users run it after a problematic session to get a checklist of what
went wrong; the heuristics are pinned by tests so each rule's
trigger condition is concrete.

## Requirements

### Requirement: Analyze SHALL be pure rules, no LLM, no network
The analyzer SHALL produce its report from local JSONL alone, with
no external API calls and no statistical model. Each heuristic SHALL
be an explicit predicate on the event list with an actionable hint
attached. The user SHALL be able to read the source and predict the
output for a given log.

#### Scenario: Offline analysis
- **WHEN** the user runs `diting analyze /tmp/wifi.jsonl` with airplane mode on
- **THEN** the report renders identically to an online run

### Requirement: The report SHALL open with span / counts / connection timeline
Every report SHALL begin with: log file path, total event count by
type, time span (first event → last event in human-readable
duration), and a connection timeline derived from the
`connection_update` log-only stream. The timeline SHALL show each
contiguous "associated to BSSID X for Y minutes" segment.

#### Scenario: 4-hour session on home Wi-Fi
- **WHEN** the user analyzes a log spanning 4 hours
- **THEN** the report header reads `span: 4h 02m`, the connection timeline shows one row per associated period, and the time-axis matches local-TZ wall clock

### Requirement: Insights SHALL be produced by named heuristics with explicit trigger conditions
Each heuristic SHALL be defined as a self-contained block producing an
`Insight` (`severity`, `title`, `detail`, optional `todo`). Heuristics SHALL
not share state; each runs independently against the full event list and the
aggregated report. The set of bundled heuristics covers: stale-gateway
probing, sustained loss, repeated disassociations, weak roam targets, RF stir
bursts coinciding with latency spikes, and — for a long-timeline capture (a
span at or above a documented threshold, OR multi-file / `--since` input) — a
**temporal / population** family:

- **Arrival rhythm** — names a high-volume category's peak and quiet hour(s)
  and whether its activity is concentrated (a top-few-hours share above a
  documented threshold) or spread, read against the event's own timezone hour.
- **Off-hours activity** — scene-aware: activity during the scene's
  expected-quiet band (office overnight, home workday) above a floor is
  surfaced as more noteworthy than the same activity in-hours.
- **Population & dwell** — distinct *physical* devices counted via the stable
  familiarity identity ladder (manufacturer payload → service-data id →
  vendor/name → vendor-group), NEVER the rotating BLE `identifier`; a
  resident-vs-passer-by split (by hours present) and a dwell distribution
  (transient / lingering / resident, with p50 / p90) from the seen→left spans.
  Sightings with no stable identity are reported as unkeyable, not invented
  devices.
- **Cross-signal coincidence** — when two categories peak in the same hour(s)
  (e.g. loss bursts and the BLE-arrival ramp), an insight states the
  coincidence as a hypothesis (not a cause) with a concrete follow-up capture
  window.

#### Scenario: Repeated AP disassociation
- **WHEN** the log carries ≥ 3 `link_state` events with `state="disassociated"` in a 10-minute window
- **THEN** the report includes an Insight titled "Repeated disassociations", a detail describing the count, and a `todo` suggesting Wi-Fi driver / hand-off investigation

#### Scenario: BLE arrivals have a daily rhythm
- **WHEN** a long-span log's `ble_device_seen` events concentrate in a few hours (e.g. an evening peak and a near-silent overnight floor)
- **THEN** an Insight names the peak and quiet hours and reads the concentration, rather than only reporting a flat total

#### Scenario: Population counted by stable identity, not rotating id
- **WHEN** the same physical BLE devices appear under many rotated `identifier` values across a long log
- **THEN** the population insight counts distinct devices by the stable familiarity key (so a handful of physical devices is not reported as thousands), and splits residents (present across most of the span) from brief pass-bys

#### Scenario: Dwell distribution surfaces foot-traffic
- **WHEN** most `ble_device_left` spans are very short (e.g. a majority under two minutes)
- **THEN** an Insight reports the transient / lingering / resident split (with p50 / p90) and reads it as high transient foot-traffic rather than a stable device population

#### Scenario: Off-hours activity is flagged scene-aware
- **WHEN** an office-scene log shows meaningful activity during the overnight expected-quiet band
- **THEN** an Insight surfaces the off-hours activity as noteworthy, framed against the office baseline

#### Scenario: Cross-signal coincidence is a hypothesis, not a cause
- **WHEN** loss bursts and the BLE-arrival peak fall in the same hour(s)
- **THEN** an Insight states the coincidence and offers a hypothesis plus a concrete next capture window, without asserting causation

#### Scenario: Short per-session log stays lean
- **WHEN** a single log spans well under the long-timeline threshold and no `--since` / multi-file input is given
- **THEN** the temporal / population family does NOT fire and the report matches the legacy per-session shape

### Requirement: Loss-percent rendering SHALL handle both 0..1 fractions and 0..100 percent
The analyzer SHALL detect the loss-percent encoding heuristically
(any sample ≥ 1.5 → 0..100 percent; otherwise 0..1 fraction) via
`_scaled_loss_pct` and SHALL render consistently as percent in the
report. Older logs stored loss as fractions, newer logs as percent;
heuristic thresholds SHALL apply against the post-scaled value.

#### Scenario: Old log with 0..1 fractions
- **WHEN** the log has `loss_pct` values like `0.42`
- **THEN** the report renders `42%` and the "sustained loss" heuristic compares against the post-scaled threshold

### Requirement: Duration formatting SHALL use units honestly — `1s`, never `1 min`
`_format_duration` SHALL render seconds-scale durations as `<n>s`
(e.g. `45s`), minute-scale as `<n>m <ss>s` (e.g. `4m 12s`), hour-
scale as `<n>h <mm>m`. Never round a sub-minute span up to "1 min" —
that misled users into thinking events were further apart than they
were.

#### Scenario: A 30-second span renders as 30s
- **WHEN** the report has a span of exactly 30 seconds
- **THEN** it renders `30s`, never `0 min` or `1 min`

### Requirement: The "what to do next" section SHALL exist when ANY insight fires
If at least one heuristic produced an Insight, the report SHALL end
with a "TODO" section listing each Insight's `todo` hint as a
bulleted line. If no Insight fired, the report ends with a single
"No issues detected" line. This section is the user's actionable
takeaway — the rest is context.

#### Scenario: Clean log
- **WHEN** the user analyzes a session with zero events from any heuristic-tracked type
- **THEN** the report ends with `No issues detected`, no TODO list

#### Scenario: Several issues
- **WHEN** three heuristics fire
- **THEN** the report ends with a TODO section containing three bulleted `todo` lines, one per Insight

### Requirement: Analyze SHALL consume `session_meta` and surface scene in the report header
`diting analyze` SHALL parse the first line of each input JSONL as a potential `session_meta` event; when present, the report header SHALL include a "Scene:" line naming the scene plus its resolution source.

For multi-file glob input where input JSONLs were captured under different scenes, the report header SHALL summarise the mix (e.g., `Scenes: 3 × home, 1 × office`) rather than picking one. Per-network rankings and the top-contributors table SHALL note when their data spans multiple scenes so the user reads ranks knowing different baselines are mixed.

JSONL files written by pre-`session_meta` diting builds SHALL be tolerated — when `session_meta` is absent, the analyzer SHALL render `Scene: unknown (pre-scene-aware capture)` in the report header and proceed without scene-derived assumptions.

#### Scenario: Single-session report header surfaces scene
- **WHEN** `diting analyze diting-20260522-130000.jsonl` runs against a JSONL whose first line is `{"type":"session_meta","scene":"office","scene_source":"cli",...}`
- **THEN** the report header includes `Scene: office (cli)`

#### Scenario: Multi-session mix is reported
- **WHEN** `diting analyze logs/*.jsonl --since 30d` runs across files captured under different scenes
- **THEN** the header summarises the scene mix instead of picking one

#### Scenario: Pre-scene-aware log degrades gracefully
- **WHEN** the input JSONL has no `session_meta` line (e.g. a v1.5.0 capture)
- **THEN** the report renders `Scene: unknown (pre-scene-aware capture)` and continues normally

### Requirement: `--for-llm` SHALL inject scene context into the prompt template
The Markdown prompt written by `diting analyze --for-llm` SHALL include a `[Scene context]` paragraph immediately before the role section. The paragraph is sourced from `scene_defaults(scene)["llm_prior"]` and tells the LLM what baseline to expect for the captured environment, framed as "look for departures from this baseline, not the baseline itself". For a long-timeline capture the paragraph SHALL also state the observed temporal rhythm (peak / quiet hours) so the LLM has the rhythm up front.

For single-scene input the paragraph mentions the scene + observed BSSID / BLE counts from the data. For multi-scene input the paragraph names the mix and instructs the LLM to compare across scenes.

For JSONL input lacking `session_meta` the paragraph SHALL still be present but acknowledge the gap: "Scene unknown (pre-scene-aware capture). Apply general priors only."

The prompt SHALL additionally include a **temporal & population lenses** section directing the LLM to reason about: activity rhythm and clustering by hour; device recurrence by STABLE identity (with an explicit caution that BLE MACs rotate, so per-sighting ids over-count); dwell (transient vs resident); cross-signal coincidence; off-hours anomalies relative to the scene; and to state what each time pattern *implies* (occupancy, congestion windows, a lingering unfamiliar device) rather than restating counts.

#### Scenario: Office-mode capture gives the LLM the office prior
- **WHEN** `diting analyze diting-office.jsonl --for-llm` runs against an office-scene log
- **THEN** the prompt section of the generated file includes a `[Scene context]` paragraph mentioning `office` mode and the "dense enterprise env" prior; the paragraph appears BEFORE the role / tasks / output-format / guardrail sections

#### Scenario: Multi-scene bundle acknowledges the mix
- **WHEN** the bundle spans both home-scene and office-scene logs
- **THEN** the paragraph names the mix and instructs the LLM to compare across scenes rather than apply one prior

#### Scenario: Pre-scene-aware log
- **WHEN** the input has no session_meta
- **THEN** the paragraph notes the gap and tells the LLM to use general priors only

#### Scenario: Prompt carries the temporal lenses
- **WHEN** `diting analyze --for-llm` runs on a long-timeline log
- **THEN** the prompt includes a temporal & population lenses section naming rhythm, recurrence-by-stable-identity (with the rotating-MAC caution), dwell, coincidence, and off-hours reasoning, and asks the LLM to state what each pattern implies

### Requirement: `diting analyze` SHALL accept a `--for-llm` flag that writes a Markdown report + paste-ready prompt to a bundle directory
When `--for-llm` is set on the analyze CLI, the tool SHALL write a **single
self-contained Markdown file** (default `./diting-analysis-for-llm-<ISO-8601-
timestamp>.md` in the current working directory) and SHALL copy that file's
content to the system clipboard by default. `-o` / `--out-dir` names the output
location: a value ending in `.md` is the exact output file; any other value is
a directory the file is written into under the default name. An `-o` value that
already exists as a non-directory, non-`.md` file SHALL be a usage error
(exit 2), not a crash.

The file SHALL contain, in order:

1. The paste-ready analyst prompt. The template SHALL include: a role / data
   context line (string-substituted with the analyzed span and files); a task
   list (identify top patterns; name likely root cause + supporting evidence;
   suggest follow-ups; restate trends with explicit confidence tags; respect
   anonymization handles when present); an output-format instruction
   (markdown, conclusions-first, mark inferences as "hypothesis"); and a
   "don't speculate beyond data" guardrail.
2. A separator, then the Markdown report — the same data the terminal report
   produces (Scope, per-file timelines, all cross-session blocks, all
   per-session heuristic insights). The Markdown report SHALL use fenced
   ` ```text ` blocks for ASCII charts, Markdown tables for ranked data, and
   include a `## Glossary` section defining diting-specific terms.

The clipboard SHALL receive the same (anonymized, when `--anonymize` is set)
content; failure to reach the clipboard (e.g. `pbcopy` unavailable) SHALL
degrade silently with the written file as the fallback.

#### Scenario: `--for-llm` writes one combined file
- **WHEN** the user runs `diting analyze diting-*.jsonl --since 30d --for-llm`
- **THEN** the tool writes one `diting-analysis-for-llm-<timestamp>.md` under the cwd that contains both the analyst prompt and the full report, and that single file is non-empty

#### Scenario: `--for-llm` copies the content to the clipboard by default
- **WHEN** `--for-llm` succeeds
- **THEN** the combined file content is placed on the system clipboard (no extra flag needed), so the user can paste it straight into an AI chat

#### Scenario: `-o` names a file or a directory
- **WHEN** the user runs `--for-llm -o /tmp/run.md` (or `-o /tmp/dir`)
- **THEN** the file is written to `/tmp/run.md` (or `/tmp/dir/diting-analysis-for-llm-<timestamp>.md`); the timestamped cwd default is NOT used

#### Scenario: Combined file includes the glossary and the prompt
- **WHEN** the written file is opened
- **THEN** it contains the analyst prompt sections (role line, numbered task list, output-format instruction, guardrail) AND a `## Glossary` section, in one document

### Requirement: After writing the bundle the CLI SHALL print terminal-side guidance copy
After `--for-llm` succeeds, the CLI SHALL print guidance that confirms the file
was written and copied to the clipboard, and points the user at **any capable
AI chat** — naming a few examples with URLs (e.g. Claude, ChatGPT, DeepSeek,
Gemini, Kimi) rather than presenting a closed list of providers. The guidance
SHALL make clear the pasted content already carries both the prompt and the
data.

When `--anonymize` is NOT set, the guidance SHALL additionally include a
one-line nudge mentioning the `--anonymize` flag for users pasting into a
public LLM.

When `--anonymize` IS set, the guidance SHALL print the in-memory handle ↔
original mapping to the terminal (and SHALL NOT write it into the file or copy
it to the clipboard) so the user can decode the LLM's references later without
leaking the mapping into a public chat.

#### Scenario: Guidance is provider-neutral and names DeepSeek among examples
- **WHEN** the user runs `--for-llm` without `--anonymize`
- **THEN** the post-write output frames the targets as "any AI chat", lists several examples including DeepSeek with URLs, confirms the clipboard copy, and includes the `--anonymize` nudge

#### Scenario: Anonymize-mode prints handle mapping to terminal only
- **WHEN** the user runs `--for-llm --anonymize`
- **THEN** the terminal prints the mapping `SSID_1 ↔ <original>` etc.; the written file contains an `## Anonymization` placeholder pointing back at the terminal, and the mapping is neither in the file nor on the clipboard

### Requirement: `--anonymize` SHALL replace privacy-sensitive identifiers with stable handles before writing the report
When `--anonymize` is set, the report-rendering pipeline SHALL replace the following with stable handles assigned in first-seen order:

| Kind | Handle prefix | What gets replaced |
|---|---|---|
| SSID | `SSID_1`, `SSID_2`, … | `event.ssid`, `event.previous_ssid`, `event.new_ssid` |
| BSSID | `AP_1`, `AP_2`, … | `event.bssid`, `event.new_bssid`, `event.previous_bssid` |
| LAN IP | `IP_1`, `IP_2`, … | `event.ip`, `event.new_ip`, `event.previous_ip`, `event.target_ip` — RFC1918 only |
| Hostname | `HOST_1`, `HOST_2`, … | `event.host`, `event.hostname`, `event.bonjour_name` |
| BLE identifier | `BLE_1`, `BLE_2`, … | `event.identifier` |
| LAN MAC | `MAC_1`, `MAC_2`, … | `event.mac` |

Public IPs (anything outside RFC1918) SHALL pass through unchanged — they're not identifying. Vendor names, service categories, event-type names, magnitudes (RTT, σ, loss %), timestamps, and aggregation counts SHALL pass through unchanged.

The handle assignment SHALL be deterministic given a fixed event ordering: re-running `--for-llm --anonymize` on the same input produces the same handles.

The JSONL log file SHALL NOT be modified by `--anonymize` — anonymization runs one-way at report-generation time so the source data stays available for future analysis.

#### Scenario: Same identifier maps to the same handle everywhere in the report
- **WHEN** the BSSID `aa:bb:cc:11:22:33` appears 30 times across roam / rf_stir / per-network blocks
- **THEN** every occurrence in the generated file renders as `AP_1` (or whichever handle was assigned at first sight)

#### Scenario: Public IPs pass through unchanged
- **WHEN** a `latency_spike` event has `target_ip=1.1.1.1` (Cloudflare public DNS)
- **THEN** the generated file renders `1.1.1.1` verbatim; the IP is not assigned a handle

#### Scenario: RFC1918 IPs get handles
- **WHEN** a `lan_host_seen` event has `ip=192.168.1.42`
- **THEN** the generated file renders the address as `IP_1` (or the next available handle); the original mapping appears only in the terminal output

#### Scenario: Vendor and category names are not anonymized
- **WHEN** the report mentions an event with `vendor="Apple, Inc."` and `category="AirPlay"`
- **THEN** both strings appear verbatim in the generated file; only identifying fields get handles

### Requirement: Anonymization mapping SHALL be surfaced to the terminal but NOT written into the report bundle
The generated file's `## Anonymization` section SHALL be a placeholder that reads (paraphrased):

> Anonymization is active. Handle ↔ original mappings were printed to your terminal when this report was generated. Keep that mapping private — pasting it into a public LLM chat defeats the anonymization purpose.

The actual mapping table SHALL print to stdout at CLI-end. The user is responsible for storing it locally (e.g. piping CLI output to a private file) before sharing the bundle.

#### Scenario: Report doesn't leak the mapping
- **WHEN** `--for-llm --anonymize` runs on input that maps `home-5G` → `SSID_1`
- **THEN** the generated file contains the string `SSID_1` but does NOT contain the string `home-5G`

#### Scenario: Terminal prints the mapping
- **WHEN** the same run completes
- **THEN** stdout contains a line like `SSID_1 ↔ home-5G` so the user can decode the LLM's output later

### Requirement: Cross-session render blocks SHALL honor locale and rank BLE by stable identity
The cross-session render blocks SHALL render their section headers and labels
in the active UI language — hour-of-day chart, day×hour heatmap, per-network
ranking, daily trend, and top contributors — no block SHALL emit untranslated
English under `--lang zh`. The top-contributors BLE sub-ranking SHALL key on the
stable familiarity identity (the same ladder the population aggregate uses),
NOT the rotating BLE `identifier`, so it ranks distinct physical devices by
total sightings rather than producing one row per rotated address. Sightings
with no stable identity SHALL be skipped, not ranked.

#### Scenario: Cross-session blocks are localized
- **WHEN** `diting analyze <long-log> --lang zh` renders the temporal / cross-session blocks
- **THEN** their headers (hour-of-day, heatmap, networks, trend, top contributors) are in Chinese, not English

#### Scenario: BLE contributors rank physical devices, not rotated addresses
- **WHEN** one physical BLE device is seen many times across many rotated `identifier` values
- **THEN** the top-contributors BLE ranking lists it once with its total sighting count, not many rows each counting one

### Requirement: The `--for-llm` document SHALL render in the active UI language
The tool SHALL render the `--for-llm` document (the analyst prompt and the
Markdown report) in the active UI language. Under `--lang zh` the prompt SHALL be
Chinese and SHALL explicitly instruct the model to respond in Chinese; the
report's section headers, table column headers, prose lines, and glossary SHALL
be Chinese. Technical identifiers — event-type names (e.g. `ble_device_seen`),
BSSIDs, vendor strings, and JSONL field names — SHALL remain verbatim regardless
of language, since the glossary defines them and the model must line them up
with the data rows. The JSON output (`--json`) is unaffected and keeps
locale-stable English keys.

#### Scenario: Chinese prompt asks for a Chinese answer
- **WHEN** the user runs `diting analyze <log> --lang zh --for-llm`
- **THEN** the written file's analyst prompt is in Chinese and includes an explicit instruction to respond in Chinese

#### Scenario: Report headers and glossary are Chinese, tokens verbatim
- **WHEN** the zh document's report section is read
- **THEN** the section headers and glossary prose are Chinese, while event-type tokens like `ble_device_seen` and BSSIDs appear verbatim

#### Scenario: English locale is unchanged
- **WHEN** the user runs `--for-llm` under the default English locale
- **THEN** the prompt and report render in English exactly as before

### Requirement: `--for-llm --raw` SHALL surface the raw event log alongside the briefing
The tool SHALL accept `--raw` with `--for-llm` (and `--raw` alone SHALL imply
`--for-llm`). With `--raw`, the briefing is written and copied to the clipboard
as usual, AND the post-write guidance SHALL direct the user to also attach the
raw JSONL event log to the AI chat. Without `--anonymize`, `--raw` SHALL
reference the **existing input log file(s)** by path and SHALL NOT rewrite or
copy them. The analyst prompt SHALL state that a raw log is attached and SHALL
instruct the model to use it for specifics while trusting the briefing's
stable-identity figures for population counts.

#### Scenario: --raw references the original log, no rewrite
- **WHEN** the user runs `diting analyze mylog.jsonl --for-llm --raw`
- **THEN** no copy of `mylog.jsonl` is written; the guidance lists `mylog.jsonl` as the file to attach alongside the briefing, and the prompt mentions the attached raw log

#### Scenario: --raw alone implies --for-llm
- **WHEN** the user runs `diting analyze mylog.jsonl --raw`
- **THEN** the briefing is produced (as if `--for-llm` were given) and the raw guidance is shown

### Requirement: `--raw --anonymize` SHALL write a scrubbed raw log instead of referencing the original
When both `--raw` and `--anonymize` are set, the tool SHALL NOT reference the
real input log (it carries real identifiers). It SHALL write one scrubbed
`diting-raw-anonymized-<ISO-8601-timestamp>.jsonl` in which the identifying
fields (SSID, BSSID, RFC1918 IP, hostname / Bonjour name, BLE identifier, LAN
MAC) are replaced with the same stable handles used in the briefing, and the
guidance SHALL reference that scrubbed file. Public IPs, vendor names,
event-type names, magnitudes, and timestamps SHALL pass through unchanged.

#### Scenario: anonymized raw is a scrubbed copy with matching handles
- **WHEN** the user runs `diting analyze mylog.jsonl --for-llm --raw --anonymize`
- **THEN** a `diting-raw-anonymized-<timestamp>.jsonl` is written whose events have BSSIDs / SSIDs / RFC1918 IPs / identifiers replaced by the same handles the briefing uses, the original log is NOT referenced, and a public IP like `1.1.1.1` is left verbatim

### Requirement: analyze SHALL synthesize a monitoring-coverage / negative-space section
The analyzer SHALL read `session_meta.monitors` + `permissions` and report, for
each *active* monitor, how many events of its kind occurred — and when that
count is zero, state that the signal was monitored and quiet rather than
unknown (e.g. "latency probed, 0 spikes/bursts → link stable"; "rf_stir active,
0 events → static environment"). A monitor that was not active SHALL be marked
"not observed," distinct from "monitored & quiet." This section SHALL appear in
the terminal report, the `--for-llm` document, and `--json`, and the analyst
prompt SHALL reference it so the model reads silence correctly. Logs without a
`monitors` manifest SHALL render as before (section omitted).

#### Scenario: zero events under an active monitor reads as "monitored & quiet"
- **WHEN** a log's `session_meta` marks `latency.active == true` and the log has no `latency_spike` / `loss_burst` events
- **THEN** the coverage section reports latency as monitored with zero spikes — framed as a stable-link signal, not "unknown"

#### Scenario: an inactive monitor is "not observed"
- **WHEN** `session_meta` marks `lan.active == false`
- **THEN** the coverage section marks LAN "not observed," NOT "nothing on the LAN"

### Requirement: analyze SHALL report steady-state connection quality
The analyzer SHALL aggregate the `quality` objects from `link_state` and
`link_sample` events into a connection-quality summary — at least RSSI p50 /
min / max, SNR p50, and the steady channel / band / PHY / security — and render
it in the terminal report, the `--for-llm` document, and `--json`. When no
`quality` data is present (older logs), the summary SHALL be omitted.

#### Scenario: connection quality reports an RSSI distribution
- **WHEN** a session logged several `link_sample` quality readings
- **THEN** the connection-quality section reports RSSI p50 (with min / max) and the steady channel / band, so a static session conveys signal strength

### Requirement: analyze SHALL report neighbor / co-channel context
The analyzer SHALL read `scan_summary` events into a neighbor summary — neighbor
count, co-channel count, and the current channel — and render it in the report,
the `--for-llm` document, and `--json`. Absent `scan_summary` data SHALL omit
the section.

#### Scenario: neighbor section conveys interference context
- **WHEN** the log's `scan_summary` events show N neighbors with M on the current channel
- **THEN** the neighbors section reports N neighbors / M co-channel, giving interference context even when no roam occurred

### Requirement: Anonymization SHALL cover all sensitive event fields, prose, private IP ranges, and output modes
When `--anonymize` is active, redaction SHALL leave no sensitive identifiers across `--for-llm`, `--json`, plain terminal rendering, or `--raw` scrubbed JSONL:
- IP anonymization SHALL redact RFC 1918, CGNAT (`100.64.0.0/10`), link-local (`169.254.0.0/16`), and identifying IPv6 addresses (including link-local, ULA, and non-public-DNS global IPv6), while preserving well-known public DNS IPs (`1.1.1.1`, `8.8.8.8`, `114.114.114.114`, etc.) verbatim.
- `scrub_event` SHALL redact both `addresses` and `addrs` IP lists, `location` / `previous_location` / `new_location` (`LOC_N`), `nbns_name` / `upnp_friendly_name`, and nested `insight.detail` dicts or strings.
- `render_markdown`, `render`, and `report_to_dict` SHALL redact insight titles/details/TODOs, `stir_locations`, `network_changes`, `associations`, `connection_quality`, `per_network`, and `top_contributors` when an `Anonymizer` is supplied.
- Running `diting analyze <log> --anonymize` without `--for-llm` (including with `--json`) SHALL apply the anonymizer rather than silently ignoring the flag; under `--json`, the handle mapping SHALL print to `stderr` so `stdout` remains valid JSON.
- `scripts/scrub_capture.py` SHALL reuse the canonical field table from `diting.analyze` rather than maintaining a diverging copy.

#### Scenario: Bonjour addresses list, rf_stir location, and insight detail are scrubbed
- **WHEN** `scrub_event` processes `bonjour_service_seen` (`addresses`), `rf_stir` (`location`), and `insight` (`detail` dict containing `ssid`, `bssid`, `identifier`)
- **THEN** none of the raw IPs, room names, SSIDs, BSSIDs, or identifiers survive in the scrubbed output

#### Scenario: CGNAT and IPv6 addresses are redacted while public DNS survives
- **WHEN** `Anonymizer.map("ip", ...)` is called on `100.64.12.34`, `169.254.10.20`, `fe80::1%en0`, `fd12::1`, and `1.1.1.1`
- **THEN** the first four receive `IP_N` handles and `1.1.1.1` passes through unchanged

#### Scenario: Markdown and plain/JSON reports redact insight details and work without --for-llm
- **WHEN** `diting analyze <log> --anonymize` or `diting analyze <log> --json --anonymize` runs on a log with network changes and private IPs in insight details
- **THEN** raw SSIDs, BSSIDs, locations, and private IPs are absent from the rendered report / JSON stdout, and the mapping is printed to terminal (`stderr` for `--json`)

### Requirement: Offline analysis SHALL sort by epoch, attribute post-roam events via binary search, bucket multi-day population by date-hour, and exclude heartbeats from off-hours ratios
Multi-file `diting analyze` loading SHALL sort merged events by parsed UTC epoch rather than lexicographical ISO strings. `aggregate_per_network()` SHALL track `roam` transitions alongside `connection_update`/`link_state` and resolve context via `bisect_right` ($O(\log M)$). `aggregate_ble_population()` SHALL bucket device presence by `(date, hour)` instead of bare `hour` (0–23). The T4 off-hours activity heuristic SHALL exclude periodic heartbeat and metadata events (`session_meta`, `link_sample`, `scan_summary`) from event-share denominators and numerators.

#### Scenario: Mixed timezone offsets sort chronologically by epoch
- **WHEN** two JSONL files contain events with `+08:00` and `+00:00` offsets representing out-of-lex-order instants
- **THEN** sorting orders them by true epoch instant

#### Scenario: Heartbeat link_sample lines alone do not trigger off-hours activity
- **WHEN** an overnight office log contains only `link_sample` and `scan_summary` lines during quiet hours
- **THEN** the T4 off-hours activity insight does not fire

### Requirement: Analyzer SHALL parse each event timestamp at most once per `analyze()` call
`analyze()` SHALL parse each input event's ISO-8601 `ts` string at most once during a single pass across core statistics, observability summaries, cross-session aggregations, and heuristics, avoiding redundant per-aggregator timestamp parsing on multi-day captures while producing identical report output.

#### Scenario: Long-timeline capture parses timestamps once per event
- **WHEN** `analyze()` processes a multi-hour capture with cross-session aggregations enabled
- **THEN** `_parse_ts()` is invoked at most `len(events)` times and the resulting `Report` matches standalone per-aggregator outputs identically

### Requirement: Analyzer SHALL prefer `stable_id` when computing BLE device identity and scrub it under `--anonymize`
`_ble_stable_key()` SHALL prefer a non-empty `stable_id` field on JSONL rows before falling back to reconstructing a coarse key from `name`/`vendor`, and `Anonymizer` / `scrub_event()` SHALL replace `stable_id` with a stable handle when `--anonymize` is enabled.

#### Scenario: Population count uses `stable_id` across rotating identifiers
- **WHEN** `aggregate_ble_population()` reads anonymous BLE sightings that share a `stable_id` across different rotating `identifier` values
- **THEN** they are counted as one distinct physical device rather than unkeyable sightings

### Requirement: Resilient JSONL parsing and router-scoped loss heuristics
`parse_jsonl()` SHALL tolerate truncated trailing UTF-8 byte sequences without raising `UnicodeDecodeError`, `analyze()` SHALL normalize missing or null event `"type"` fields to `"unknown"`, `distinct_router_ips` and the stale-gateway heuristic SHALL only consider router-targeted loss bursts, and `analyze --since` SHALL preserve the latest pre-cutoff `session_meta` context without stretching `span_start`.

#### Scenario: Truncated UTF-8 tail or null type in JSONL log
- **WHEN** a log ends with an incomplete multi-byte UTF-8 sequence or contains a JSON object with `"type": null`
- **THEN** `parse_jsonl()` and `analyze()` complete cleanly and `render_text()` renders without raising `UnicodeDecodeError` or `TypeError`

#### Scenario: WAN-only loss bursts after a roam
- **WHEN** a session has a roam and ≥5 `loss_burst` events targeting `"wan"` (`1.1.1.1`) with zero router loss bursts
- **THEN** `distinct_router_ips` excludes the WAN IP and the stale-gateway heuristic does not fire

#### Scenario: Windowed analysis preserves pre-cutoff session_meta
- **WHEN** `diting analyze --since 1h` runs on a log whose `session_meta` was emitted 3 hours earlier
- **THEN** the resulting report retains the recorded `scene` and monitoring coverage while keeping `span_start` within the 1-hour window

### Requirement: Anonymized analysis reports redact local source paths and raw BLE payloads
When `--anonymize` is active, `report_to_dict` and `render` SHALL redact local filesystem paths (`source_paths` / `header_path`) to opaque file handles (`FILE_N`), and `scrub_event` SHALL scrub `service_data_id` and `manufacturer_hex` alongside other identifying BLE fields.

#### Scenario: Anonymized JSON report hides filesystem paths
- **WHEN** `report_to_dict` is called with an active `Anonymizer` on a report loaded from `/Users/alice/run.jsonl`
- **THEN** `source_paths` contains `["FILE_1"]` and no raw local path appears in the output

### Requirement: Per-network aggregation keeps neighbor rf_stir events on the active network
`_PerNetworkAcc` SHALL only override the active connection BSSID from `ev_bssid` on connection, link, and roam events so neighbor-AP `rf_stir` events do not fabricate phantom networks combining the active SSID with a neighbor BSSID.

#### Scenario: Neighbor rf_stir event does not fabricate a phantom network entry
- **WHEN** a log records `link_state(associated, ssid="Home", bssid="aa:aa:aa:00:00:01")` followed by `rf_stir(bssid="bb:bb:bb:00:00:09")`
- **THEN** `aggregate_per_network()` attributes the stir event to `Home (aa:aa:aa:00:00:01)` rather than creating a `Home (bb:bb:bb:00:00:09)` entry

### Requirement: Analyzer SHALL rank yaml/auto scene sources above default and keep BLE glossary accurate
`analyze()` SHALL rank `session_meta` scene sources `cli > env > yaml > auto > default` and `render_markdown()` SHALL describe scene-based BLE presence gating and cluster merging in its EN and ZH glossaries.

#### Scenario: Auto-detected scene beats default across merged logs
- **WHEN** `analyze()` merges a `default` `home` `session_meta` with an `auto` `office` `session_meta`
- **THEN** the `auto` source outranks `default`

### Requirement: `session_meta` and `analyze` SHALL surface Bluetooth permission status when BLE is monitored
When BLE monitoring is wired in `CaptureEngine` or `DitingApp` and the helper supports read-only `bluetooth-authorization`, `session_meta.permissions` SHALL record `"bluetooth"` (`"granted"`, `"denied"`, `"restricted"`, or `"not_determined"`). When rendering Monitoring coverage, `diting analyze` SHALL print the Bluetooth permission status (`bluetooth permission:` / `蓝牙权限：`), and when `ble` has 0 events while `permissions.bluetooth` is not granted (`denied`, `restricted`, or `not_determined`), the zero-event verdict SHALL read `permission required` (ZH: `需要蓝牙权限`) instead of `none seen`.

#### Scenario: Analyze a log captured without Bluetooth permission
- **WHEN** `session_meta` has `monitors.ble.active = true` and `permissions.bluetooth = "not_determined"`, and the log contains 0 BLE events
- **THEN** `diting analyze` renders `ble: monitored · 0 events → permission required` and `bluetooth permission: not_determined`
- **AND** under `DITING_LANG=zh`, it renders `ble: 监听中 · 0 事件 → 需要蓝牙权限` and `蓝牙权限：等待中`
