# Proposal: Live self-test fixes and accuracy/UX polish (v2.2.3)

## Why

A comprehensive self-test of `diting v2.2.2` against a live macOS 26 Apple Silicon
environment (CLI subcommands, Swift helper, live TUI EN/ZH explore captures,
real BLE advertisements, and room privacy checkup) surfaced seven concrete
defects that directly degrade everyday accuracy and polish:

1. **Helper-owned Wi-Fi identity missing from `status`, TUI, and `stream`**:
   Even when `diting-tianer.app` has Location Services granted (`diting setup`
   reports `ready: true`) and `scan` returns unredacted SSIDs/BSSIDs,
   `diting-tianer scan` omits `iface.ssid()` and `iface.bssid()` from its
   `interface` object and has no lightweight `connection` probe. As a result,
   `diting status`, the TUI Connection panel, `diting stream`, and
   `diting analyze` display `SSID: n/a`, `BSSID: n/a`, `(unknown) 5G`,
   `permission_state: "denied"`, and break same-SSID roam scoring.
2. **Connection panel layout & dangling Tx/Max footnote**: In English, the
   11-cell label `IP / Router` touches the IPv4 value with zero whitespace
   (`IP / Router11.10.160.160`). In both languages, when CoreWLAN reports
   `Max < Tx` and the Max value is hidden, the `* Tx and Max use different
   CoreWLAN APIs and may diverge.` footnote still renders with a dangling `*`.
3. **Events panel/modal timestamp inversions & fragmented startup census**:
   BLE presence-gate graduation stamps events with `first_seen`, causing
   out-of-order rows, backwards run-length suffixes (`22:47:08 → 22:47:07`),
   and multiple split `session start` census banners interleaved with bonded
   peripherals.
4. **Unsorted / raw-UUID `diting scan` human output**: `diting scan --wifi`
   prints results in arbitrary CoreWLAN order with `?` for hidden SSIDs, and
   `diting scan --ble` prints opaque 36-char CoreBluetooth UUIDs instead of
   decoded vendor/type/device-class labels already present in the snapshot.
5. **Real-world BLE decoder & display gaps**:
   - Single-battery Apple Proximity models (`AirPods Max`, over-ear/neckband
     Beats) emit bogus `battery_right_pct: 0` / `battery_case_pct: 0`.
   - Xiaomi HyperOS / Continuity `0xFCC0` service data containing a clear UTF-8
     device name (e.g. `Xiaomi 15`) is not decoded, leaving rows as
     `Xiaomi Inc. · (unknown)`.
   - BLE Diagnostics `Closest` drops `type`/`device_class` on unnamed devices
     and renders raw legal registrant names instead of compact display names.
   - `Printer (unknown)` in vendor slot and verbose/raw UUID clutter
     (`Device Information` truncating to `Device Informat...`, vendor-mapped
     128-bit UUIDs echoing the Vendor column).
6. **Room checkup ZH i18n gaps & multi-BSSID enterprise AP false positives**:
   `diting --lang zh checkup` prints untranslated English reasons/timeout notes
   and flags hidden management VAPs sharing a `/44` BSSID prefix + channel with
   multiple named SSIDs on the same physical enterprise AP.
7. **`diting capture` CLI ergonomics**: `status`, `stop`, and `tail` reject a
   positional session name (requiring `--name`).

## Surfaces

- **Desktop (Swift Helper)**: `helper/Sources/diting-tianer/` — add `ssid`,
  `bssid`, and `channel` to `scan`'s `interface` metadata (additive) and add a
  lightweight `connection` subcommand.
- **Desktop (Python CLI / TUI / Decoders / Checkup)**: `src/diting/` — wire
  helper connection identity into `MacOSWiFiBackend`, fix Connection panel
  spacing and footnote gating, fix Events ordering / census folding, improve
  `diting scan` human output, improve `capture` positional name parsing, add
  Xiaomi `FCC0` + single-battery Apple Proximity handling, polish BLE labels,
  localize `checkup` human output and suppress co-located multi-SSID hidden
  VAP false positives, bump version to `2.2.3`.
- **Relay**: No changes.
- **Mobile (`diting-mobile`)**: No wire-contract changes; `companion-protocol`
  remains unchanged.

## Non-goals

- Changing any `--json` output schema keys or exit codes (all machine-readable
  JSON contracts remain backwards-compatible and English-keyed).
- Replacing `python-zeroconf` with a native macOS `NWBrowser` / `dns-sd`
  backend (tracked separately if needed).
