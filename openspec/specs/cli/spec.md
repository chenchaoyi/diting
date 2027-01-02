# cli Specification

## Purpose

Defines diting's command-line surface — the agent-facing subcommand
vocabulary (`status`, `scan`, `stream`, `calibrate`, `analyze`,
`companion`, `capabilities`, default-TUI; with `once`/`watch`/`monitor`
as deprecation aliases), how flags resolve (`--lang`, `--log <PATH>`,
`--config`, the shared `--duration`/`--since` grammar), the uniform
`--json` contract, and the exit-hint contract that points users at their
just-finished session log. The CLI is both the user's first contact with
the tool and the entry point an agent drives; predictable, JSON-first,
self-describing behaviour is load-bearing.

## Requirements

### Requirement: Agent-facing subcommands SHALL be `status`, `scan`, `stream`, `calibrate`, `analyze`, `companion`, `capabilities`

The CLI SHALL accept exactly these non-default subcommands, plus the default
(no-subcommand) TUI action:

- `status` — print a single Connection + permission snapshot to stdout and exit
- `scan` — print a one-shot sensor snapshot (`--wifi` / `--ble` / `--lan` /
  `--mdns`; Wi-Fi + BLE by default) to stdout and exit
- `stream` — emit a foreground, bounded canonical-JSONL event stream on stdout
  (`--sensors` selects the engine's sensor set; `--duration` optional; runs
  until Ctrl+C / SIGTERM when unbounded)
- `capture` — manage detached named capture sessions (`start` / `list` /
  `status` / `stop` / `tail`; lifecycle owned by the `capture-sessions`
  capability)
- `setup` — drive + verify the macOS TCC grants the helper needs (Location /
  Bluetooth / Notifications; behaviour owned by the `permission-setup`
  capability)
- `calibrate` — record an empty-room σ baseline (default 300 s)
- `analyze [PATH]` — post-process a JSONL log file into a report
- `companion` — pairing actions (semantics owned by the `companion-bridge`
  capability)
- `capabilities` — emit a machine-readable manifest of the CLI surface

Adding or removing a canonical subcommand MUST file an ADDED / REMOVED
Requirement on this capability. The headless sensor set driven by `scan` /
`stream` is governed by the `headless-capture` capability.

#### Scenario: Each subcommand prints its primary output
- **WHEN** the user runs `diting status`
- **THEN** one Connection snapshot is printed and the process exits 0

#### Scenario: Unknown subcommand is a usage error
- **WHEN** the user runs `diting frobnicate`
- **THEN** stderr names the unknown subcommand and the process exits 2

#### Scenario: capture is a dispatchable canonical verb
- **WHEN** an agent reads `diting capabilities --json`
- **THEN** `capture` appears in the `commands` array, and `diting capture --help` prints its actions

#### Scenario: setup is a dispatchable canonical verb
- **WHEN** an agent reads `diting capabilities --json`
- **THEN** `setup` appears in the `commands` array, and `diting setup --help` prints its usage

### Requirement: The deprecated verbs `once`, `watch`, `monitor` SHALL forward to their canonical replacements

The CLI SHALL keep `once`, `watch`, and `monitor` registered as deprecation
aliases for at least one release:

- `once` → `status`
- `watch` → `stream`
- `monitor` → `stream`

Invoking an alias SHALL run the canonical handler unchanged AND print exactly one
deprecation line to **stderr** of the form `diting: 'once' is deprecated; use
'status'`. The notice SHALL go to stderr even under `--json` so that stdout stays
pure JSON. The `capabilities` manifest SHALL list each alias and its canonical
target under a `deprecated_aliases` map.

#### Scenario: Old verb still works with a notice
- **WHEN** the user runs `diting once --json`
- **THEN** stdout carries the same JSON object as `diting status --json`
- **AND** stderr carries one `diting: 'once' is deprecated; use 'status'` line
- **AND** the process exits 0

#### Scenario: Alias notice never pollutes JSON stdout
- **WHEN** the user runs `diting monitor --json | jq .`
- **THEN** jq parses every stdout line; the deprecation notice appears only on stderr

### Requirement: `status` SHALL print a single Connection + permission snapshot

`status` (the renamed `once`) SHALL print one Connection snapshot and exit. With
`--json` it SHALL print exactly one JSON object carrying the connection snapshot,
permission state, and backend name. When the host is not associated to any
network, `status` SHALL still print a well-formed (dis-associated) snapshot and
exit with code 1 per the exit-code convention.

#### Scenario: Associated host
- **WHEN** the user runs `diting status --json` while connected
- **THEN** stdout is one JSON object with the connection, permission state, and backend; exit 0

#### Scenario: Not associated
- **WHEN** the user runs `diting status` while not on any Wi-Fi
- **THEN** a dis-associated snapshot is printed and the process exits 1

### Requirement: `scan` SHALL print a one-shot sensor snapshot

`scan` SHALL collect a single snapshot from the selected sensors and exit. Flags
`--wifi`, `--ble`, `--lan`, and `--mdns` select sensors; with none, `--wifi` and
`--ble` run (the always-available pair). `--duration D` bounds the collection
window for the streaming sensors (BLE / LAN / mDNS; default a few seconds). With
`--json`, stdout SHALL be one JSON object keyed by sensor (`wifi`, `ble`, `lan`,
`mdns` — only the requested keys present), each value a list of results; without
`--json`, a human table per sensor. Wi-Fi results come from the helper scan; BLE
results are decoded via the registered decoders; LAN and mDNS results are the
latest snapshot from a brief poller sweep. A sensor that is unavailable (e.g.
helper missing, permission denied, no network) SHALL surface a structured error
for that sensor without aborting the others. Exit follows the convention: `0` if
any selected sensor returned data, `1` if none did, `2` on usage error.

#### Scenario: Combined Wi-Fi + BLE snapshot
- **WHEN** the user runs `diting scan --json`
- **THEN** stdout is one JSON object with a `wifi` array and a `ble` array; exit 0

#### Scenario: Single sensor
- **WHEN** the user runs `diting scan --wifi --json`
- **THEN** stdout carries only the `wifi` array

#### Scenario: LAN snapshot
- **WHEN** the user runs `diting scan --lan --json`
- **THEN** stdout is one JSON object whose `lan` value is a list of discovered hosts (or a structured `{"error",...}` when LAN discovery cannot run)

#### Scenario: mDNS snapshot
- **WHEN** the user runs `diting scan --mdns --json`
- **THEN** stdout is one JSON object whose `mdns` value is a list of discovered Bonjour services

#### Scenario: One sensor unavailable
- **WHEN** the user runs `diting scan --json` with Bluetooth permission denied
- **THEN** the `wifi` array is present and the `ble` value is a structured `{"error",...}`; exit follows the convention (0 if any sensor succeeded)

### Requirement: `stream` SHALL emit canonical JSONL on stdout with no other output

`stream` (subsuming the headless role of `monitor`) SHALL produce ONLY the
canonical event-log JSONL stream on stdout — the same schema `analyze` consumes —
with no banner, progress, or decorative text. All status / error messages SHALL
go to stderr. `--duration D` SHALL bound the run; when omitted, the stream runs
until Ctrl+C or SIGTERM. SIGTERM SHALL flush the final event and exit cleanly.

`stream` SHALL accept `--sensors a,b,…` to select which sensors the underlying
capture engine drives, from `wifi`, `latency`, `rf`, `ble`, `lan`, `mdns`, plus
`all` (every available sensor). The default SHALL be `wifi,latency,rf` — the
historical headless set — so an unflagged `stream` is behaviourally unchanged and
never starts BLE scanning or LAN active-probing unasked. An unknown sensor token
SHALL be a usage error (exit 2) naming the bad token. When `ble`, `lan`, or
`mdns` are selected, `stream` SHALL emit their canonical device-discovery events
(BLE seen/left, LAN host seen/left/dhcp-rotation, Bonjour service seen/left) on
the same stdout JSONL stream, and the `session_meta.monitors` manifest SHALL
report the sensors actually wired (not a hard-coded subset).

#### Scenario: Pipe to jq
- **WHEN** the user runs `diting stream | jq 'select(.type=="roam")'`
- **THEN** jq receives only valid JSON lines; nothing breaks the pipeline

#### Scenario: Bounded run
- **WHEN** the user runs `diting stream --duration 10s`
- **THEN** the stream emits canonical JSONL for ~10 s, flushes, and exits 0

#### Scenario: Default sensor set is unchanged
- **WHEN** the user runs `diting stream` with no `--sensors`
- **THEN** the engine drives only Wi-Fi + latency + RF stir, and `session_meta.monitors` reports `ble` and `lan` inactive

#### Scenario: Full sensor set
- **WHEN** the user runs `diting stream --sensors all --duration 30s`
- **THEN** the stream additionally emits BLE / LAN / Bonjour device-discovery events as they occur, and `session_meta.monitors` reports the active sensors

#### Scenario: Unknown sensor token
- **WHEN** the user runs `diting stream --sensors wifi,sonar`
- **THEN** stderr names the unknown `sonar` token and the process exits 2

#### Scenario: Pipe to head closes cleanly
- **WHEN** the user runs `diting stream | head -n 10`
- **THEN** the stream exits cleanly via SIGPIPE after head closes; no zombie process

### Requirement: `capabilities` SHALL emit a machine-readable manifest of the CLI surface

`diting capabilities` SHALL emit a self-describing manifest built from the same
declarative command table that drives parsing and `--help`, so the manifest can
never drift from actual behaviour. With `--json` it SHALL print one JSON object
with a top-level integer `schema_version` (starting at `1`), a `commands` array
(each entry: `name`, `summary`, `flags` as `{name,type,default,repeatable}`,
`output` one of `json-object|json-lines|text|tui`, and `exit_codes`), a
`deprecated_aliases` map, and the global exit-code convention. Without `--json`
it SHALL pretty-print the same information. Every dispatchable canonical verb
SHALL appear in `commands`, and every entry in `commands` SHALL be dispatchable.

#### Scenario: Agent discovers the surface
- **WHEN** an agent runs `diting capabilities --json`
- **THEN** stdout is one JSON object with `schema_version`, a `commands` array covering every canonical verb, and a `deprecated_aliases` map; `jq .` parses cleanly

#### Scenario: Manifest matches dispatch
- **WHEN** the manifest is compared against the dispatcher's known subcommands
- **THEN** the set of canonical `commands[].name` equals the set of dispatchable canonical verbs (no orphans either way)

### Requirement: `--duration` and `--since` SHALL share a uniform grammar across commands

Commands that bound a time window SHALL accept a uniform grammar: `--duration D`
on `scan`/`stream` and `--since D` on `analyze`, where `D` is `<int>` seconds or
`<int>` suffixed with `s`/`m`/`h` (e.g. `30s`, `5m`, `2h`). An unparseable value
SHALL be a usage error (exit 2) with a one-line stderr message naming the flag.
`--since` SHALL reuse the existing `analyze` duration grammar so the two are
identical.

#### Scenario: Suffix forms
- **WHEN** the user runs `diting stream --duration 5m`
- **THEN** the stream is bounded to 300 s

#### Scenario: Bad duration
- **WHEN** the user runs `diting scan --duration soon`
- **THEN** stderr names the bad `--duration` value and the process exits 2

### Requirement: `--lang en|zh` SHALL override env / locale resolution
The `--lang` flag SHALL be the highest-priority language source,
overriding `DITING_LANG` env var and the system locale. Invalid
values SHALL exit non-zero with a clear error message; missing
value (`--lang` without an argument) SHALL also exit non-zero.

#### Scenario: ZH user wants EN UI for one run
- **WHEN** they run `diting --lang en` on a `LANG=zh_CN` system
- **THEN** the UI renders English

#### Scenario: Typo
- **WHEN** they run `diting --lang fr`
- **THEN** the CLI prints "unsupported language: 'fr'" and exits non-zero

### Requirement: `--log [PATH]` SHALL enable JSONL logging with sensible defaults
The TUI default action SHALL accept `--log` with optional value:

- `--log /tmp/foo.jsonl` — log to that exact path
- `--log` (no value) — log to a default path under
  `diting-<YYYYMMDD-HHMMSS>.jsonl` in the current directory

The log file SHALL be created on-demand at first event; an unwritable
directory SHALL be reported via `notify` and the TUI SHALL continue
without logging rather than crash.

#### Scenario: User wants a log but doesn't care where
- **WHEN** they run `diting --log`
- **THEN** the tool creates `./diting-20260509-153012.jsonl` (or similar timestamp) and emits events into it

#### Scenario: Path under a read-only directory
- **WHEN** they run `diting --log /etc/wifi.jsonl` (no write permission)
- **THEN** the TUI shows a notification and continues running unlogged, exit code 0

### Requirement: TUI exit SHALL print a tip pointing at the just-written log
After a TUI session that wrote to `--log`, the CLI SHALL print to
stdout (NOT stderr — must be pipeable):

```
tip: summarise this session with
       diting analyze <path>
```

If `--log` was not used, the exit hint SHALL be omitted. The hint
SHALL appear AFTER any final session statistics, just before
returning from the entry point.

#### Scenario: User logged a session, quits with `q`
- **WHEN** they exit the TUI
- **THEN** the last line on stdout is the analyze tip with the file path filled in

#### Scenario: User did not pass --log
- **WHEN** they exit
- **THEN** no tip is printed; only any final-stats line

### Requirement: `--config <PATH>` SHALL accept a custom inventory file location
The `--config <PATH>` flag SHALL override the default `aps.yaml`
search path (current working directory). A missing file SHALL
silently fall back to empty inventory (per `inventory` capability) —
NOT an error.

#### Scenario: Multi-site user
- **WHEN** they run `diting --config ~/.diting/home.yaml` and tomorrow `diting --config ~/.diting/office.yaml`
- **THEN** AP names load from the appropriate file each session

### Requirement: `diting` with no subcommand SHALL launch the TUI
The default action SHALL be the interactive TUI. Users invoking
`diting` (no subcommand) SHALL get the four-panel dashboard with
no further configuration. SHALL NOT print help text first; SHALL
NOT require any flag.

#### Scenario: First-time user
- **WHEN** they run `diting`
- **THEN** the TUI starts immediately, no preamble

### Requirement: `--notify` SHALL be valid on both the default TUI subcommand and `monitor`
The `--notify` flag SHALL be parseable on both `diting` (default TUI subcommand) and `diting monitor`. The flag is a boolean toggle (no argument). When set, the running process SHALL raise macOS Notification Centre alerts for the three anomaly event types per the `anomaly-watchdog` capability spec. When unset, no `osascript` invocations SHALL occur and the rest of each subcommand's behaviour SHALL remain unchanged from v0.8.0.

Watchdog SEMANTICS — severity gate, silence window, env-var configuration, notification body composition — live in the `anomaly-watchdog` capability, not in `cli`. This Requirement is only about the flag being recognised at the two entry points.

#### Scenario: TUI user enables notifications
- **WHEN** the user runs `diting --notify` (default subcommand)
- **THEN** the TUI launches as normal and additionally raises OS notifications when anomaly events fire (subject to the watchdog severity gate + silence window)

#### Scenario: TUI user does not enable notifications
- **WHEN** the user runs `diting` with no flag (default subcommand)
- **THEN** the TUI launches as normal and NO `osascript` invocations occur regardless of which events fire

#### Scenario: headless watchdog
- **WHEN** the user runs `diting monitor --notify`
- **THEN** the headless monitor emits JSONL events AND raises OS notifications (same semantics as the TUI path)

#### Scenario: headless without `--notify`
- **WHEN** the user runs `diting monitor` (no `--notify`)
- **THEN** the headless monitor emits JSONL events with NO `osascript` invocations

### Requirement: `--scene SCENE` SHALL select one of the four named scenes for the session
The `--scene` flag SHALL accept exactly one of `home`, `office`, `public`, `audit`. The flag is global — valid on the default TUI subcommand, `monitor`, `calibrate`, and any future subcommand that runs pollers.

Resolution precedence is documented in the `scenes` capability and SHALL be honoured here: `--scene` (highest) > `DITING_SCENE` env var > default `home`.

Invalid values SHALL exit non-zero with a clear error listing the four accepted names. Missing value (`--scene` with no argument) SHALL exit non-zero.

The resolved scene SHALL be threaded through every subcommand that constructs a `BLEPoller`, so the poller's `presence_gate_s` default matches `scene_defaults(scene)["ble_presence_gate_s"]` unless `--ble-presence-gate D` explicitly overrides it. Override precedence: explicit `--ble-presence-gate` > scene-derived default.

#### Scenario: User in an office picks the office scene
- **WHEN** they run `diting --scene office`
- **THEN** the BLE presence gate defaults to 15 s (not the home / default 5 s)

#### Scenario: Explicit `--ble-presence-gate` overrides scene
- **WHEN** they run `diting --scene office --ble-presence-gate 5s`
- **THEN** the BLE presence gate is 5 s; the scene name is still `office` (used by session_meta and LLM context)

#### Scenario: Invalid scene name
- **WHEN** they run `diting --scene shop`
- **THEN** stderr prints "unsupported scene: 'shop'" and lists the four valid names; the process exits non-zero

#### Scenario: Missing value
- **WHEN** they run `diting --scene` (no argument)
- **THEN** stderr prints a clear error; the process exits non-zero

### Requirement: `--version` SHALL print the running version and exit 0
`diting --version` SHALL print exactly one line `diting <version>` to stdout (where `<version>` is the value of `importlib.metadata.version("diting")`) and exit with status 0. The flag SHALL be recognised at the top level only; passing it after a subcommand (`diting once --version`) SHALL be ignored or rejected by the subcommand's own argument parser.

If `importlib.metadata.version("diting")` raises `PackageNotFoundError` (e.g. an unusual install layout without a dist-info record), `--version` SHALL print `diting 0+unknown` and exit 0 — it MUST NOT crash.

#### Scenario: User asks for the version
- **WHEN** the user runs `diting --version`
- **THEN** stdout has exactly one line `diting <X.Y.Z>` matching `pyproject.toml`'s `version` field
- **AND** the process exits with status 0
- **AND** no TUI is launched, no helper is spawned, no log file is written

#### Scenario: Frozen binary reports the same version as the source build
- **WHEN** the user installs via `curl ... | bash` and runs `diting --version`
- **THEN** the output matches what `uv run diting --version` prints from a checkout at the same tag

### Requirement: `DITING_LAN_PROBE=0|1` env var SHALL override the scene's `lan_active_probe` default at process startup
The CLI SHALL read the env var `DITING_LAN_PROBE` at process startup. Accepted values:

- `1` — force active LAN probing ON regardless of the active scene's default (overrides `public`'s passive default).
- `0` — force active LAN probing OFF regardless of the active scene's default (overrides `home`/`office`/`audit` defaults).
- unset (or blank) — fall through to the scene default from `scene_defaults(scene)["lan_active_probe"]`.

Any other value (e.g. `true`, `yes`, `on`) SHALL print a one-line stderr warning and fall through as if unset. The env var SHALL be documented in `diting --help` under the global-options section alongside `DITING_LANG`, `DITING_SCENE`, `DITING_LAN_INVENTORY_WIDE`.

A companion env var `DITING_LAN_UPNP_FETCH=0|1` SHALL gate the optional HTTP fetch of UPnP LOCATION URLs. Default is `1` (fetch enabled). Setting `0` keeps M-SEARCH active but skips the follow-up HTTP GET. Same parse rules as `DITING_LAN_PROBE`.

#### Scenario: Public scene forced to probe via env
- **WHEN** `DITING_LAN_PROBE=1 diting` is invoked on a public Wi-Fi (auto-detected scene `public`)
- **THEN** the LAN poller runs NBNS + SSDP + mDNS-meta every sweep tick despite the scene's default `lan_active_probe=False`

#### Scenario: Home scene forced silent via env
- **WHEN** `DITING_LAN_PROBE=0 diting` is invoked at home
- **THEN** the LAN poller runs ICMP + ARP only; no NBNS / SSDP / mDNS-meta packets are emitted

#### Scenario: UPnP LOCATION fetch disabled via env
- **WHEN** `DITING_LAN_UPNP_FETCH=0 diting` is invoked
- **THEN** SSDP M-SEARCH still runs (when scene/env permit) and `LANHost.upnp_server` is populated, but `upnp_friendly_name` / `upnp_model` remain None (no HTTP GET fired)

#### Scenario: Invalid value warns and falls through
- **WHEN** `DITING_LAN_PROBE=yes diting` is invoked in `home` scene
- **THEN** a single stderr warning is printed; the LAN poller defaults to the scene knob (probing ON, since home defaults to active)

#### Scenario: Both env vars documented in --help
- **WHEN** the user runs `diting --help`
- **THEN** the global-options section includes a line for `DITING_LAN_PROBE` and a line for `DITING_LAN_UPNP_FETCH` with brief descriptions, in the same style as `DITING_LANG` and `DITING_SCENE`

### Requirement: The default TUI subcommand SHALL render a startup splash during the synchronous TCC-probe phase
The default `diting` subcommand SHALL host a startup splash in front of the `_ensure_helper_ready` TCC-probe phase. The splash SHALL render the canonical pixel-art beast mark with optional micro-motion animation, alongside a status-line block ticking down each probe step (`helper located`, `checking Location Services`, `checking Bluetooth`) as the underlying `_helper.has_*` callables resolve. The splash SHALL tear down cleanly before any post-probe permission-grant prompt flow runs (helper-bundle `open` + grant-polling loop) so that path retains its existing instructional prose unaltered.

The splash SHALL NOT change probe timing — wall-clock latency through `_ensure_helper_ready` is the same as before this requirement. The splash is perceived-latency only.

The splash SHALL be hosted by a new `src/diting/splash.py` module exposing `run_with_splash(steps, *, console=None)` where `steps` is an iterable of `(label, callable)` pairs. Each callable returns a truthy value on success; falsy values mark the step `[✗]`. Exceptions raised by a callable SHALL be caught for the duration of the splash render, mark the step `[✗]`, then re-raised after teardown so existing exception-driven error paths continue to fire.

The animation SHALL preserve the brand mark's silhouette and palette frame-to-frame:

- All frames SHALL have the same row count and column count as the canonical `_LOGO_MARK_ART` constant in `src/diting/tui.py`.
- All frames SHALL use the brand-orange foreground (`#fea62b`) on the surface background, with no per-cell colour variation.
- Adjacent frames SHALL differ by no more than two cells from each other (micro-motion only — ear shift, eye blink, etc.). The frame data SHALL NOT redraw or substitute the beast.

Frame cycle rate SHALL be in the range 3-4 Hz so the redraw is one Rich `Live` tick per frame; total redraw cost is negligible vs the probe wall-clock.

#### Scenario: Interactive TTY user launches `diting` with both TCC grants in place
- **WHEN** the user runs `diting` in an interactive terminal (≥ 30 columns) with Location Services and Bluetooth permissions granted to the helper bundle
- **THEN** the splash renders the beast mark + a three-line status block; status lines tick `[..]` → `[✓]` as each probe resolves; after all three resolve, the splash tears down and the Textual alt-screen takes over without leaving residual glyphs on the scroll-back

#### Scenario: Probe callable returns falsy
- **WHEN** `_helper.has_permission(binary)` returns `False` because Location Services is not granted to the helper bundle
- **THEN** the corresponding status line ticks to `[✗]`; the splash tears down; the existing `Permissions required:` instructional prose prints; the helper-bundle `open` + grant-polling loop begins (without splash)

#### Scenario: Probe callable raises
- **WHEN** `_helper.has_bluetooth_permission(binary)` raises an OS error (e.g. helper binary disappeared mid-run)
- **THEN** the splash catches the exception, marks the step `[✗]`, tears down, then re-raises so existing exception handling in the parent `_ensure_helper_ready` flow remains in effect

#### Scenario: Splash is bypassed in non-interactive environments
- **WHEN** stdout is not a TTY (e.g. user runs `diting | tee log.txt` or `diting < /dev/null`)
- **THEN** the splash SHALL detect via `console.is_terminal == False` and SHALL print a single plain line `"diting starting..."` instead of attempting Live rendering; the underlying probes run to completion unchanged

#### Scenario: Splash collapses in narrow terminals
- **WHEN** stdout is a TTY but `console.size.width < 30` (very narrow side pane)
- **THEN** the splash SHALL render one static frame of the beast plus the status-line block, updating the status lines via `\r` overwrites rather than driving Rich `Live`

#### Scenario: Probe wall-clock latency is preserved
- **WHEN** the user benchmarks startup with the splash enabled versus a synthetic environment where the splash is bypassed
- **THEN** the wall-clock time spent inside `_ensure_helper_ready` SHALL be the same in both runs to within ±50 ms (the splash render layer adds no probe-blocking work; the only added cost is Rich `Live` redraw, which is measured in microseconds per frame at 4 Hz)

#### Scenario: Splash does not leak past alt-screen entry
- **WHEN** `_ensure_helper_ready` returns and the Textual alt-screen takes over via `DitingApp(...).run()`
- **THEN** no Rich `Live` instance remains active; the terminal's pre-splash cursor position is restored; the alt-screen renders without competing for stdout writes

### Requirement: The CLI SHALL never surface an uncaught traceback
`main()` SHALL wrap subcommand dispatch so that no unexpected exception reaches
the interpreter's default handler. `SystemExit` SHALL propagate unchanged (so
deliberate usage / runtime exit codes are preserved) and `KeyboardInterrupt`
SHALL exit cleanly. Any other exception SHALL be reported as a single
`diting: <message>` line on stderr and SHALL exit with code 1 — never a stack
trace. Setting `DITING_DEBUG=1` SHALL re-raise so developers still get the full
traceback.

#### Scenario: An unexpected runtime error is a clean message
- **WHEN** a subcommand hits an uncaught exception (e.g. a filesystem error)
- **THEN** the process prints one `diting: …` line to stderr and exits 1, with no Python traceback

#### Scenario: Debug mode restores the traceback
- **WHEN** the same error occurs with `DITING_DEBUG=1` set
- **THEN** the full traceback is printed (for development)

#### Scenario: Intentional usage exit is unaffected
- **WHEN** a subcommand calls `sys.exit(2)` for a usage error
- **THEN** the process exits 2 (the guard does not rewrite deliberate exits)

### Requirement: `analyze --for-llm` SHALL take its output directory via `--out-dir`, not a greedy positional
`--for-llm` SHALL be a boolean flag. The bundle output directory SHALL be given
by `-o` / `--out-dir DIR` (with `--for-llm=DIR` accepted for back-compat); a
bare `--for-llm` followed by the input log SHALL NOT consume the log as the
output directory. When no output directory is given, the bundle SHALL default
to `diting-llm-<timestamp>/`. If the resolved output directory already exists
as a non-directory file, the CLI SHALL emit a usage error and exit 2 rather
than crash.

#### Scenario: The reported crash no longer happens
- **WHEN** the user runs `diting analyze --for-llm <log.jsonl>`
- **THEN** `<log.jsonl>` is treated as the input, the bundle is written to the default `diting-llm-<timestamp>/`, and the process does not crash

#### Scenario: Out-dir given explicitly
- **WHEN** the user runs `diting analyze <log.jsonl> --for-llm -o /tmp/bundle`
- **THEN** the bundle is written under `/tmp/bundle`

#### Scenario: Out-dir collides with a file
- **WHEN** the resolved output directory path already exists as a regular file
- **THEN** the CLI prints a usage error and exits 2, not a traceback

### Requirement: The CLI SHALL document subcommand help and a stable exit-code convention

Each subcommand SHALL accept `--help` / `-h` and print its own usage with at
least one EXAMPLES entry and a note of its automation surface (`--json` where
applicable). The per-subcommand help text SHALL be generated from the same
declarative command table that backs `capabilities`, so help and manifest cannot
drift. The CLI SHALL follow a documented exit-code convention: `0` success, `1`
runtime error (including `status` when not associated), `2` usage error (unknown
flag / bad argument / unknown subcommand). The top-level `diting --help` SHALL
state this convention and point at `diting capabilities` for the machine-readable
surface.

#### Scenario: Per-subcommand help
- **WHEN** the user runs `diting analyze --help`
- **THEN** analyze-specific usage, flags, an example, and the `--json` note are printed and the process exits 0

#### Scenario: Exit codes are consistent
- **WHEN** an unknown flag is passed to a subcommand
- **THEN** the process exits 2; a successful run exits 0; an uncaught runtime error exits 1

#### Scenario: Top-level help points at capabilities
- **WHEN** the user runs `diting --help`
- **THEN** the output states the exit-code convention and references `diting capabilities` for the machine-readable command surface

### Requirement: All read commands SHALL support `--json`

`status`, `scan`, `stream`, `analyze`, and `capabilities` SHALL each accept
`--json`. Under `--json`, `status`/`scan`/`analyze`/`capabilities` SHALL print
exactly one JSON document to stdout and `stream` SHALL print newline-delimited
JSON (one object per event). stdout SHALL carry ONLY the JSON — every banner,
hint, deprecation notice, and human prose SHALL go to stderr — and any error
SHALL be emitted as a JSON object (`{"error": <message>, "code": <int>}`) on
stderr with the matching exit code. JSON keys and values SHALL be locale-stable
English regardless of `--lang`. All five commands SHALL share one JSON-output
implementation so purity and error semantics are identical across them.

#### Scenario: analyze emits one parseable JSON document
- **WHEN** the user runs `diting analyze <log> --json`
- **THEN** stdout is a single JSON object carrying the report's counts, timeline, aggregates, and insights, and `stdout | jq .` parses cleanly

#### Scenario: status emits a connection snapshot
- **WHEN** the user runs `diting status --json`
- **THEN** stdout is one JSON object with the connection snapshot, permission state, and backend

#### Scenario: stream emits a JSON line-stream
- **WHEN** the user runs `diting stream --json`
- **THEN** each event is one JSON object on its own line, tailable by an agent

#### Scenario: JSON mode keeps stdout pure
- **WHEN** any `--json` command also has chrome to show (scene banner, permission hint, deprecation notice)
- **THEN** that chrome is written to stderr and stdout stays valid JSON

#### Scenario: Errors are JSON under --json
- **WHEN** a `--json` run fails (bad input, runtime error)
- **THEN** the failure is a JSON object on stderr with an `error` message and a numeric `code`, and the exit code follows the documented convention

### Requirement: `--notify` SHALL be valid on both the default TUI subcommand and `stream`

The `--notify` flag SHALL be parseable on both `diting` (default TUI subcommand)
and `diting stream`. The flag is a boolean toggle (no argument). When set, the
running process SHALL raise macOS Notification Centre alerts for the anomaly
event types per the `anomaly-watchdog` capability spec. When unset, no
`osascript` invocations SHALL occur and the rest of each subcommand's behaviour
SHALL remain unchanged. Because `monitor` forwards to `stream`, `diting monitor
--notify` SHALL continue to work via the alias.

Watchdog SEMANTICS — severity gate, silence window, env-var configuration,
notification body composition — live in the `anomaly-watchdog` capability, not in
`cli`. This Requirement is only about the flag being recognised at the two entry
points.

#### Scenario: TUI user enables notifications
- **WHEN** the user runs `diting --notify` (default subcommand)
- **THEN** the TUI launches as normal and additionally raises OS notifications when anomaly events fire (subject to the watchdog severity gate + silence window)

#### Scenario: headless watchdog
- **WHEN** the user runs `diting stream --notify`
- **THEN** the headless stream emits JSONL events AND raises OS notifications (same semantics as the TUI path)

#### Scenario: alias keeps working
- **WHEN** the user runs `diting monitor --notify`
- **THEN** the alias forwards to `stream`, the deprecation notice prints to stderr, and notifications fire as for `diting stream --notify`

#### Scenario: headless without `--notify`
- **WHEN** the user runs `diting stream` (no `--notify`)
- **THEN** the headless stream emits JSONL events with NO `osascript` invocations

### Requirement: `update` SHALL check for and install the latest diting release

`diting update` SHALL resolve the latest published release of diting, compare it
with the running version, and report or perform an upgrade. It SHALL be a
canonical verb listed in `--help` and the `capabilities` manifest, and SHALL NOT
emit the scene-detection banner.

`update` SHALL resolve the latest version from the GitHub releases API and treat
a leading `v` as insignificant when comparing versions. With `--json` it SHALL
print exactly one object `{current, latest, update_available}` to stdout and exit
0 (it SHALL NOT install). With `--check` it SHALL report whether an update is
available in human-readable prose and SHALL NOT install. With neither flag, when
the latest release is newer than the running version, `update` SHALL upgrade by
re-running the canonical one-line installer pinned to the resolved version (via
`DITING_VERSION`), so the binary and the Swift helper bundle refresh through the
same path a fresh install uses; when already current it SHALL say so and exit 0.

If the latest version cannot be resolved (network or parse failure), `update`
SHALL report the failure without a traceback and exit non-zero — as a
`{"error","code"}` object on stderr under `--json`, or a one-line message on
stderr otherwise.

#### Scenario: Reports an available update as JSON
- **WHEN** the user runs `diting update --json` and a newer release exists
- **THEN** stdout is one object `{current, latest, update_available: true}` and the exit code is 0, with no install performed

#### Scenario: Already on the latest release
- **WHEN** the user runs `diting update` and the running version is the latest
- **THEN** it reports that diting is already current and exits 0 without installing

#### Scenario: Check-only does not install
- **WHEN** the user runs `diting update --check` and a newer release exists
- **THEN** it reports the available upgrade and exits without re-running the installer

#### Scenario: Installs the latest when newer
- **WHEN** the user runs `diting update`, a newer release exists, and they proceed
- **THEN** `update` re-runs the canonical installer pinned to the resolved version so the binary and helper bundle are upgraded

#### Scenario: Network failure is reported cleanly
- **WHEN** the latest version cannot be resolved
- **THEN** `update` prints a one-line error to stderr (or a `{"error","code"}` object under `--json`) and exits non-zero, with no traceback

### Requirement: The top-level `--help` SHALL list every canonical subcommand

`diting --help` (the top-level usage) SHALL list every canonical subcommand the
CLI dispatches — the same set advertised in the `capabilities` manifest — so a
user can discover the whole surface from the help text alone. When a canonical
subcommand is added or removed, the top-level usage SHALL be updated in the same
change; the usage text SHALL NOT advertise a subset.

#### Scenario: Help lists all canonical verbs
- **WHEN** the user runs `diting --help`
- **THEN** the output lists every canonical subcommand (including `capture`, `setup`, and `update`), matching the verb set in `diting capabilities --json`

### Requirement: Non-sensor CLI commands SHALL NOT eagerly import `MacOSWiFiBackend` or run scene auto-detection
Importing `diting.cli` and invoking non-sensor commands (`--help`, `--version`, `capabilities`, `analyze`, `companion`, `capture`, `setup`, `update`) SHALL NOT eagerly import `diting.macos_backend` or trigger synchronous CoreWLAN/ARP scene auto-detection at startup; scene detection SHALL run only when launching the TUI or `stream` (including its `watch` / `monitor` aliases).

#### Scenario: Offline commands avoid CoreWLAN import and scene probes
- **WHEN** the user runs `diting --help`, `diting capabilities --json`, or `diting analyze <log.jsonl>`
- **THEN** `diting.macos_backend` is not imported and `_resolve_scene_at_startup` is not called

### Requirement: CLI SHALL provide `replay` for chronological JSONL event playback
The CLI SHALL register `replay` as a canonical verb accepting `[PATH]`, `--speed`, `--type`, `--limit`, `--no-delay`, and `--json`. It SHALL sort events by parsed UTC epoch, filter by optional `--type` list, support instant/JSONL or paced terminal playback, and never import `diting.macos_backend` or trigger scene auto-detection.

#### Scenario: Filtered chronological replay
- **WHEN** the user runs `diting replay capture.jsonl --type roam,loss_burst --no-delay`
- **THEN** only `roam` and `loss_burst` events are printed in chronological order and the process exits 0

#### Scenario: Machine-readable JSONL replay
- **WHEN** the user runs `diting replay capture.jsonl --limit 5 --json`
- **THEN** stdout contains up to 5 valid JSONL lines in chronological order with no human chrome

### Requirement: CLI SHALL provide `troubleshoot` for scenario-guided Wi-Fi diagnostics
The CLI SHALL register `troubleshoot` as a canonical verb accepting a scenario (`zoom`, `slow`, or `roam`), optional `--log PATH` for offline diagnosis, and `--json` for structured output (`scenario`, `source`, `verdict`, `checks`, `recommendations`). Unknown scenarios SHALL exit 2.

#### Scenario: Offline Zoom troubleshooting on a lossy log
- **WHEN** the user runs `diting troubleshoot zoom --log bad-call.jsonl --json`
- **THEN** stdout is a JSON object with `"scenario": "zoom"`, `"source": "log"`, `"verdict": "critical"` or `"warn"`, concrete check items, and prioritized recommendations

#### Scenario: Unknown troubleshoot scenario
- **WHEN** the user runs `diting troubleshoot bogus`
- **THEN** stderr names the invalid scenario and the process exits 2

### Requirement: CLI SHALL provide `checkup` for explicit room-privacy and hidden-camera inspection
The CLI SHALL register `checkup` as a canonical verb accepting `--json`, `--no-ports`, `--no-wifi`, and `--duration D`. When invoked, `diting checkup` SHALL perform an explicit on-demand room privacy checkup combining:
- local LAN inventory sweep + ONVIF WS-Discovery (UDP `239.255.255.250:3702`) + optional bounded camera TCP port checks (`554`, `8554`, `1935`, `8000`, `37777`, skipped when `--no-ports` is passed), and
- optional nearby Wi-Fi scan inspection for spy-camera direct-AP SSID patterns and very close-range hidden SSIDs (skipped when `--no-wifi` is passed).

Under `--json`, stdout SHALL emit a single JSON object containing `verdict` (`"clear"` or `"findings"`), `lan_hosts_scanned`, `wifi_aps_scanned`, `onvif_devices`, `lan_findings`, `wifi_findings`, `errors`, and `limitations` (explicitly noting that offline SD-card or cellular cameras cannot be detected over LAN/Wi-Fi). `diting checkup --help` SHALL NOT import `diting.macos_backend` or trigger scene auto-detection.

#### Scenario: Machine-readable checkup with camera finding
- **WHEN** the user runs `diting checkup --json` and a LAN host responds to ONVIF WS-Discovery or exposes camera ports/fingerprints
- **THEN** stdout is a single JSON object with `"verdict": "findings"`, populated `lan_findings` with `confidence` and `reasons`, non-empty `limitations`, and exit code `0`

#### Scenario: Clear checkup without Wi-Fi or port probing
- **WHEN** the user runs `diting checkup --no-ports --no-wifi --json` on a clean subnet
- **THEN** Wi-Fi scanning and TCP port probes are skipped, `"verdict": "clear"` is emitted, and exit code is `0`

#### Scenario: Unknown option is a usage error
- **WHEN** the user runs `diting checkup --bogus`
- **THEN** stderr reports the unknown option and the process exits `2`

### Requirement: `diting scan` human output SHALL sort by signal and display decoded BLE identity, `diting capture` SHALL accept positional session names, and `diting checkup` SHALL localize human output and suppress co-located multi-SSID hidden VAPs

The CLI SHALL sort human-readable `diting scan` rows by signal strength and render decoded BLE identity, accept optional positional session names in `diting capture status|stop|tail`, suppress co-located enterprise multi-SSID hidden VAP false positives in `run_room_checkup`, and localize `diting checkup` human output while keeping `--json` English.

#### Scenario: `diting scan --wifi` and `--ble` human output is sorted and readable
- **WHEN** a user runs `diting scan --wifi` or `diting scan --ble` without `--json`
- **THEN** Wi-Fi rows are ordered by RSSI descending with `(hidden)` for blank SSIDs and channel/band metadata, and BLE rows show decoded vendor/type/device-class labels instead of raw CoreBluetooth UUIDs

#### Scenario: `diting capture` accepts positional session names for `status`, `stop`, and `tail`
- **WHEN** a user runs `diting capture status <name>`, `diting capture stop <name>`, or `diting capture tail <name>` without `--name`
- **THEN** the command resolves `<name>` identically to `--name <name>`

#### Scenario: `diting checkup` suppresses co-located enterprise hidden VAPs and translates ZH output
- **WHEN** a hidden BSSID shares its 11-hex-digit physical-AP prefix and channel with two or more named SSIDs in the same scan
- **THEN** `run_room_checkup` does not flag that hidden VAP as a standalone spy-camera AP, and `diting --lang zh checkup` renders localized reasons and timeout notes in human output while keeping `--json` keys and strings English

### Requirement: Destructive CLI subcommands SHALL honor `--help` in any position, validate flags before mutating state, enforce positive PIDs, and align exit codes with contracts

The CLI SHALL print help without side effects when `-h`/`--help` appears after a subcommand action, validate `--relay` before deleting an existing pairing, require `pid > 0` before signalling processes in `SessionStore`, exit `1` from `diting setup --json` when not ready, validate `capture start` flags before spawning, handle log rotation in `capture tail -f`, accept `replay --speed 0` while rejecting non-finite values, and prevent contradictory `troubleshoot` verdicts.

#### Scenario: `companion unpair --help` prints help without unpairing
- **WHEN** a user runs `diting companion unpair --help` or `diting companion pair --help`
- **THEN** the command prints help and exits 0 without deleting any pairing state or remote channel

#### Scenario: `SessionStore` rejects non-positive or boolean PIDs
- **WHEN** a capture session record contains `pid <= 0` or a boolean
- **THEN** `pid_alive()` returns `False` and `stop()` never calls `os.kill`

#### Scenario: `capture start` rejects invalid flags before spawning
- **WHEN** a user runs `diting capture start --name bad --sensors bogus` or `--duration bogus`
- **THEN** the command exits 2 without spawning a background process

### Requirement: Consistent global flag forwarding to stream and capture
`diting --ble-presence-gate <dur> --notify stream` SHALL forward both flags to `CaptureEngine`, and `diting --scene <name> capture start` SHALL persist `--scene <name>` into the detached `stream` argv.

#### Scenario: Detached capture inherits scene flag
- **WHEN** a user invokes `diting --scene office capture start --name work`
- **THEN** `SessionStore.build_argv()` includes `--scene office` before `stream`

### Requirement: Companion status JSON, readable replay summaries, and ZH troubleshoot/analyze parity
`diting companion status --json` SHALL output a machine-readable pairing summary without secret keys, `diting replay` SHALL format `link_sample` and `scan_summary` as concise human-readable lines, and ZH human output for `troubleshoot` and `analyze` SHALL localize check names, check summaries, source mode, and permission status while keeping JSON output stable English.

#### Scenario: Machine-readable companion status
- **WHEN** a user runs `diting companion status --json`
- **THEN** stdout emits valid JSON containing `"paired"` and pairing metadata without `"secretbox_key"`

### Requirement: Room privacy checkup SHALL verify camera banners, audit gateway security, and detect BLE trackers
`diting checkup` SHALL expand bounded camera port probing with read-only RTSP `OPTIONS` and HTTP `<title>`/`WWW-Authenticate` banner verification, SHALL evaluate nearby BLE advertisements for personal trackers (AirTag/Find My, Samsung SmartTag, Tile, Chipolo, Google FMDN) and BLE spy-cam beacons, and SHALL run a read-only gateway security audit (UPnP IGD port-mapping enumeration, NAT-PMP UDP 5351 probe, risky gateway management ports, and DNS NXDOMAIN hijack check) unless disabled with `--no-gateway` or `--no-ble`.

#### Scenario: RTSP OPTIONS confirmation promotes camera finding to high confidence
- **WHEN** a LAN host has TCP port `554` open and replies with an `RTSP/1.0 200 OK` header
- **THEN** `assess_lan_host_camera()` records the RTSP banner evidence and marks the finding `high` confidence

#### Scenario: Gateway audit reports UPnP port mappings and NAT-PMP exposure
- **WHEN** `diting checkup --json` runs against a gateway with active UPnP IGD mappings or NAT-PMP enabled
- **THEN** the JSON payload includes a `gateway_audit` section listing discovered port mappings, `nat_pmp_enabled`, risky open ports, and DNS check results

### Requirement: Checkup BLE tracker detection SHALL distinguish separated offline beacons from nearby Apple devices and Fast Pair headphones
`assess_ble_surveillance()` SHALL flag Apple `0x004C` type `0x12` advertisements as trackers ONLY when the declared `0x12` TLV length is `>= 21` (separated/offline beacon) and no `0x07` AirPods/Beats TLV or non-tracker Apple hardware class is present; it SHALL detect Google Find My Device Network via `FEAA` service data frame `0x40`/`0x41` rather than Google Fast Pair (`FE2C`).

#### Scenario: Nearby Apple heartbeat and Fast Pair headphones do not trigger tracker findings
- **WHEN** `assess_ble_surveillance()` evaluates `4c0012020002`, an AirPods Pro compound frame (`4c001202...0711...`), or a `FE2C` headphone
- **THEN** it returns `None`

### Requirement: Gateway DNS audit SHALL separate local Fake-IP TUN proxies from DNS NXDOMAIN hijacking
`probe_dns_health()` SHALL resolve two distinct random `.invalid` hostnames and `classify_nxdomain_probe()` SHALL classify rotating private/CGNAT IPs or RFC 2544 `198.18.0.0/15` responses as `dns_fake_ip_proxy = True` with `dns_nxdomain_hijacked = False`.

#### Scenario: Rotating TUN Fake-IP proxy does not trigger a DNS hijack finding
- **WHEN** two distinct `.invalid` queries resolve to `172.19.3.87` and `172.19.3.88`
- **THEN** `classify_nxdomain_probe()` returns `(False, True, ("172.19.3.87", "172.19.3.88"))`

### Requirement: Room checkup SHALL report unavailable verdict when all sensors fail
When every requested checkup sensor yields zero scanned items and one or more errors were recorded, `run_room_checkup()` SHALL set `CheckupReport.verdict` to `"unavailable"` rather than `"clear"`, and human CLI output SHALL suppress the `"No networked cameras or suspicious spy-camera APs detected."` reassurance line.

#### Scenario: All sensors fail during room checkup
- **WHEN** `run_room_checkup()` completes with zero LAN hosts, zero ONVIF devices, zero Wi-Fi APs, zero BLE devices, unavailable gateway audit, and at least one error
- **THEN** `report.verdict` is `"unavailable"` and human output prints the unavailable verdict without claiming no cameras were detected

### Requirement: CLI argument parsing SHALL validate empty sensor lists and duration flags consistently
`diting checkup --duration` SHALL reject missing or flag-like values (such as `--duration --json`), `diting calibrate --duration` SHALL accept duration suffixes (`Ns`/`Nm`/`Nh`) via `_parse_duration_seconds`, `diting stream --sensors` SHALL reject empty-after-splitting lists such as `",,,"` with exit code 2, and `diting setup` SHALL exit with code 130 on `KeyboardInterrupt`.

#### Scenario: Checkup duration followed immediately by another flag
- **WHEN** the user runs `diting checkup --duration --json`
- **THEN** the CLI exits with status 2 and emits an invalid-duration error

#### Scenario: Empty comma-only sensors list
- **WHEN** `_parse_sensors(",,,")` is invoked
- **THEN** it fails with a usage error instead of silently falling back to defaults

### Requirement: Checkup banner completeness, reduced false positives, and idle-aware troubleshoot
`run_room_checkup()` SHALL probe HTTP port 80 banners and ONVIF responder IPs, SHALL suppress co-located hidden VAPs when `>= 1` named SSID shares the same `/44` radio and channel, SHALL assign `confidence="medium"` to distant (`< -85 dBm`) BLE trackers, and `assess_gateway_audit()` SHALL NOT mark UPnP IGD with 0 active port mappings as `verdict="findings"`. `troubleshoot` SHALL skip the low `tx_rate` warning when `tx_rate_idle=True`, SHALL surface missing monitor coverage in log mode, and SHALL localize `RSSI` and `SNR` check summaries in ZH.

#### Scenario: UPnP IGD with zero active port mappings keeps gateway audit clear
- **WHEN** `assess_gateway_audit()` receives `upnp_igd_found=True` and `upnp_mappings=()` with no risky ports, no NAT-PMP, and no DNS hijacking
- **THEN** `report.verdict == "clear"` and `report.findings == ()`

### Requirement: Troubleshoot human output SHALL localize the network_changes check label in EN and ZH
`_HUMAN_CHECK_LABELS` in `src/diting/cli/troubleshoot_cmd.py` and the ZH catalog in `src/diting/i18n.py` SHALL provide human-readable labels for `"network_changes"` (`Network changes` / `网络切换`).

#### Scenario: Troubleshoot renders localized network_changes check label
- **WHEN** `troubleshoot` renders a report containing a `network_changes` check in EN or ZH
- **THEN** the label prints `Network changes` in EN and `网络切换` in ZH rather than raw `network_changes`

### Requirement: BLE surveillance checkup SHALL exclude connected/named AirPods and Apple 0x12 AirPods beacons
`assess_ble_surveillance()` SHALL exclude connected peripherals and non-tracker Apple devices identified by `name`, `type`, `device_class`, or Apple `0x12` status byte hardware class `3` (AirPods) from `tracker` findings.

#### Scenario: User's own AirPods Pro broadcasting Find My 0x12 is not flagged as a tracker
- **WHEN** `assess_ble_surveillance()` evaluates an advertising or connected device named `Chaoyi's AirPods Pro` carrying an Apple `0x12` Find My payload
- **THEN** it returns `None` instead of a high-confidence tracker finding

### Requirement: `stream` flag validation SHALL precede scene resolution and startup banners SHALL localize cleanly
`diting stream --help` and invalid `diting stream` options SHALL short-circuit before `_resolve_scene_and_lan()` so no CoreWLAN/ARP probes run and no scene banner is printed to stderr. Startup scene banner reasons (`classify_environment()`), `gateway MAC {mac}` match labels, and `DITING_LAN_PROBE` `on`/`off` fallback labels SHALL route through `i18n.t()` with EN/ZH parity.

#### Scenario: stream --help does not probe Wi-Fi or print a scene banner
- **WHEN** the user runs `diting stream --help` or `diting stream --unknown`
- **THEN** `_resolve_scene_and_lan()` is not invoked and no scene banner is emitted to stderr

#### Scenario: Startup scene reasons localize in ZH
- **WHEN** `DITING_LANG=zh` is active and `classify_environment()` runs
- **THEN** the returned reason string is translated into Chinese

### Requirement: `checkup` SHALL report non-granted or unavailable BLE permission as an explicit note
When `diting checkup` includes BLE probing and observes zero BLE devices because Bluetooth permission is `not_determined`, `denied`, or `restricted`, or because the helper is `incompatible`, `unavailable`, or reports an error (such as Bluetooth powered off), `run_room_checkup()` SHALL append a clear English diagnostic string to `CheckupReport.errors` rather than silently reporting zero BLE devices. Human output SHALL display this note localized for the active language while `--json` SHALL keep the stable English message.

#### Scenario: Checkup run with ungranted Bluetooth permission
- **WHEN** `diting checkup` runs on macOS where `diting-tianer.app` has Bluetooth authorization `not_determined` and zero BLE devices are observed
- **THEN** `CheckupReport.errors` includes a `BLE scan unavailable: Bluetooth permission not_determined ...` note guiding the user to run `diting setup`
- **AND** `diting checkup --json` emits the English note while `DITING_LANG=zh diting checkup` renders the localized Chinese note

#### Scenario: Checkup run with Bluetooth powered off
- **WHEN** `BLEPoller` reports `permission_state == "error"` and zero BLE devices are observed
- **THEN** `CheckupReport.errors` includes a `BLE scan unavailable: Bluetooth powered off or helper exited with error` note

### Requirement: `diting report` SHALL summarize 7×24 network stability, fault attribution, jitter time-of-day patterns, and newcomer device dwell
The CLI SHALL provide `diting report [--days <N>] [--markdown] [--json]` backed by `diting.weekly_report.build_weekly_report()`. Over the requested window (default `7` days, validated as a finite number in `(0, 36500]`), the report SHALL compute:
- `score` (`0..100`) and `grade` (`"A"` | `"B"` | `"C"` | `"D"`),
- interval-merged `uptime_pct`, `outage_count`, and `total_downtime_s`,
- fault attribution across `wan` (ISP upstream), `router` (local gateway), and `wifi` (local association),
- 7-day `daily_buckets` (date, outage count, downtime seconds, spike count, daily score, and sparkline string),
- 24-hour local time-of-day distribution and `peak_issue_window` (e.g. `"14:00-16:00"` when outages/spikes cluster, or `null` when clean),
- newcomer and unfamiliar device dwell summary from `FamiliarityStore` (`new_lan_count`, `new_ble_count`, `unconfirmed_lan_count`, and top lingering unconfirmed devices with `days_seen` and `dwell_ewma_s`).

#### Scenario: Machine-readable JSON report
- **WHEN** the user runs `diting report --days 7 --json`
- **THEN** stdout prints one valid JSON object with English keys (`days`, `score`, `grade`, `uptime_pct`, `attribution`, `daily_buckets`, `sparkline`, `peak_issue_window`, `devices`) and exits 0

#### Scenario: Invalid `--days` fails closed with exit code 2
- **WHEN** the user runs `diting report --days nan --json` or `diting report --days 0`
- **THEN** the CLI emits a structured error and exits with code 2

### Requirement: `diting companion pair` and `diting companion unpair` SHALL support `--json`
`diting companion pair [--relay <URL>] [--json]` SHALL emit `{"paired": true, "channel": ..., "relay_url": ..., "qr_uri": ..., "camera_enabled": false}` on stdout without ASCII QR art when `--json` is passed, and `diting companion unpair [--json]` SHALL emit `{"paired": false, "removed": <bool>}` when `--json` is passed.

#### Scenario: Menu Bar or agent mints pairing via JSON CLI
- **WHEN** `diting companion pair --json` is executed
- **THEN** stdout contains a single parseable JSON object carrying a valid `diting-pair://v4/...` `qr_uri`, `channel`, and `relay_url`, and the state file is saved with `0600` permissions

### Requirement: `devices` and `history` SHALL be dispatchable canonical CLI verbs alongside consistent `outages` and peer-aware `companion status`
The CLI SHALL expose `diting devices` (`list`, `trust`, `flag`, `reset`, `trust-active` with `--unconfirmed`, `--active`, `--alias`, `--json`) to inspect and update `FamiliarityStore` device trust states, and `diting history` (`--since`, `--category`, `--search`, `--limit`, `--markdown`, `--json`) to query unified outage and daemon event history. `diting outages` SHALL apply the same isolated router CoPP/unrouted-commute artifact filter as `diting report` by default (exposing `--raw` for unfiltered records), and `diting companion status [--json]` SHALL report decrypted paired mobile peer metadata (`peers`, `awaiting_peer`) when paired.

#### Scenario: Confirming an unconfirmed LAN device via CLI
- **WHEN** the user runs `diting devices trust aa:bb:cc:dd:ee:ff --alias "Living Room TV" --json`
- **THEN** `FamiliarityStore` persists `trust_state="confirmed"` and `alias="Living Room TV"` for `lan:aa:bb:cc:dd:ee:ff`, stdout prints a JSON confirmation object, and the process exits 0

#### Scenario: Querying unified historical activity by category
- **WHEN** the user runs `diting history --since 7d --category outages --json`
- **THEN** stdout emits a structured JSON object containing chronological outage history entries matching `diting outages --days 7`, and exits 0

### Requirement: `diting notify` CLI SHALL inspect and update persistent notification preferences
The CLI SHALL expose `diting notify` (`status`, `mode`, `snooze`, `desktop`, `mobile`, `cooldown`, `category`, `--json`) to inspect and mutate persistent notification preferences shared by `diting daemon`, `diting.app` Menu Bar, TUI, and companion sync.

#### Scenario: User pauses notifications for 1 hour from CLI
- **WHEN** the user runs `diting notify snooze 1h --json`
- **THEN** the CLI writes `snooze_until` 1 hour ahead into `notifications.json` (`0600`) and prints JSON confirmation with exit code 0
