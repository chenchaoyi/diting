<sub>**English** · [中文](docs/zh/DEVELOPMENT.md)</sub>

# diting — Contributing & Development

> [`README.md`](README.md) ([中文](docs/zh/README.md)) covers what `diting` does and how to install and use it.
> This guide covers local development, testing gates, architecture internals, and cross-repo synchronization.

`diting` runs on **OpenSpec 2.x spec-driven development (SDD)**. Every behaviour-affecting change starts on a new branch with a proposal under `openspec/changes/<id>/` (including a mandatory six-surface `## Surfaces` section), ships with tests and regression guards, passes `make check`, and archives into `openspec/specs/<capability>/spec.md` **in the same PR**.

## Canonical contributor entry points

| Document | Purpose |
|---|---|
| [`AGENTS.md`](AGENTS.md) | Single source of truth for repo orientation, deploy boundaries, and review-blocking rules |
| [`docs/architecture.md`](docs/architecture.md) ([中文](docs/zh/architecture.md)) | Two-repository, six-surface (`CLI`, `TUI`, `Daemon`, `Menu Bar`, `Relay`, `Mobile`) blueprint |
| [`docs/workflow.md`](docs/workflow.md) ([中文](docs/zh/workflow.md)) | Branch naming, OpenSpec 2.x lifecycle, Bug-to-Guard class-wide sweep discipline, same-PR archive |
| [`tests/TESTING.md`](tests/TESTING.md) ([中文](docs/zh/TESTING.md)) | Canonical test plan — update EN + ZH test rows *before* adding or changing automated tests |
| [`docs/RELEASE.md`](docs/RELEASE.md) ([中文](docs/zh/RELEASE.md)) | Release tarballs, Developer ID signing & Apple notarization, Homebrew Tap push, Release Test Report |
| [`openspec/README.md`](openspec/README.md) | Full index of all 33 canonical capability specs under `openspec/specs/` |
| [`SECURITY.md`](SECURITY.md) | Secret storage boundaries, rotation order, blind-relay contract, and active-probe guards |
| [`docs/TROUBLESHOOTING.md`](docs/TROUBLESHOOTING.md) | Recurring engineering pitfalls (pinned OpenSpec 2.2.0, `TERM=dumb`, TCC `cdhash`, snapshot `--check`) |

## Local setup & pre-push gate

```bash
git config core.hooksPath .githooks   # enable local pre-push guard against direct main pushes
uv sync --all-groups                  # install Python runtime + dev + release deps
make helper                           # build + sign helper/diting.app (auto-uses Developer ID if in Keychain, else ad-hoc)
open helper/diting.app                # grant Location → Bluetooth → Notifications once
uv run diting                         # launch TUI against in-repo helper/diting.app
```

Before opening or updating a PR, run the full local gate (`make check`):

```bash
make check
```

`make check` executes every required CI gate locally:

```bash
uv run ruff check src tests scripts
uv run pytest
DITING_LANG=zh uv run pytest
(cd relay && npm test)
(cd helper && swift test)
uv run python scripts/tui_snapshot.py --mode regression --check
./scripts/check-design.sh
```

> **Note:** Always run `python3 scripts/openspec_check.py --specs` (pinned `@fission-ai/openspec@2.2.0`, invoked inside `./scripts/check-design.sh`) rather than unpinned `openspec validate`, and always pass `--check` to `scripts/tui_snapshot.py --mode regression` so assertion failures exit non-zero.

Useful individual targets (`make help` lists all):

```bash
make test              # uv run pytest (unit + Textual smoke)
make test-all          # pytest across EN, DITING_LANG=zh, and LC_ALL=zh_CN.UTF-8
make test-system       # synthetic TUI snapshot regression (--mode regression --check)
make relay-test        # Cloudflare Worker + D1 + Durable Object vitest suite (54 tests)
make helper-test       # Native macOS Swift XCTest Menu Bar & helper suite (L1 + L2 AppKit layout + L3 integration)
make test-design       # Verify Six-Layer x Six-Surface test architecture & 100% TESTING.md coverage
make design-check      # workflow + OpenSpec + hygiene + EN/ZH docs parity + protocol manifest + test architecture
make sync-mobile       # regenerate companion-protocol + sync shared tables to ../diting-mobile + run Dart conformance
make preview           # regenerate both EN and ZH README TUI SVG previews
```

## Capability map (33 canonical specs)

See [`openspec/README.md`](openspec/README.md) for direct links to every `openspec/specs/<capability>/spec.md`:

- **Wireless & LAN sensing:** `wifi-scanning`, `roam-detection`, `inventory`, `bluetooth-scanning`, `ble-decoders`, `mdns-scanning`, `lan-inventory`, `link-health`, `environment-monitor`
- **Intelligence, events & security:** `events`, `event-log`, `salience`, `insights`, `threats`, `familiarity-store`, `scenes`, `analyze`, `anomaly-watchdog`
- **Desktop surfaces & runtime:** `tui-shell`, `wifi-detail-modal`, `ble-detail-modal`, `bonjour-detail-modal`, `cli`, `headless-capture`, `capture-sessions`, `macos-helper`, `permission-setup`, `installation`, `i18n`
- **Companion & encrypted cross-network sync:** `companion-protocol`, `companion-bridge`, `companion-sync`, `remote-camera`

## Bilingual UI & documentation parity

English and Chinese are equal first-class surfaces in `diting`:

1. **Runtime UI strings (`src/diting/i18n.py`).** Route every user-visible string through `t(...)` using the English string as key, and add/update the matching `_ZH` entry in the same commit. Use `pad_cells` / `fit_cells` instead of `str.ljust` in column-aligned TUI widgets because CJK glyphs occupy two terminal cells.
2. **Documentation parity (`./scripts/check-design.sh` step 4/5).** Every edit to `README.md`, `DEVELOPMENT.md`, `CHANGELOG.md` (at release time), `tests/TESTING.md`, `helper/README.md` (`docs/zh/HELPER.md`), `docs/<file>.md`, or `docs/explainers/<file>.md` MUST land with its matching `docs/zh/` mirror in the same PR (`docs/TROUBLESHOOTING.md` and `docs/design/` are the only single-language exceptions).
3. **Preview SVGs.** `docs/preview*.svg` and `docs/preview*.zh.svg` render from the deterministic fixture backend in `docs/_capture_preview.py`. Rerun `make preview` whenever a TUI layout or label change affects the hero views.

## Architecture internals

### Resolving a physical AP from a BSSID

`NetworkInventory` clusters multiple radios/VAPs onto one physical AP using two rules gated by a last-octet proximity window (`radio_overrides` in `aps.yaml` always takes precedence):

1. **First five octets match + `+8` last-byte window.** Enterprise and mesh APs allocate radio BSSIDs as `mgmt_mac + N` for small `N` (`1..6`). Requiring the BSSID's last byte to sit within `+8` of `mgmt_mac` (picking the closest match) prevents collisions when a controller assigns neighboring APs out of the same OUI block (`…:3c:07`, `…:3c:15`, `…:3c:54`).
2. **Octets 2..5 match + same window.** Vendors such as H3C split user SSIDs and internal radios across sibling OUI prefixes (`40:fe:95:…` and `44:fe:95:…`) while keeping chip serial octets `2..5` identical. Matching octets `2..5` within the same last-octet window folds both radios onto one physical AP (~`1 / 2^32` accidental collision probability).

### Stable associated channel via `SCDynamicStore`

`MacOSWiFiBackend` reads the current associated channel from `SCDynamicStore`'s top-level `CHANNEL` key rather than `CWInterface.wlanChannel().channelNumber()`. Because macOS performs periodic off-channel background scans while associated, polling CoreWLAN at 1 Hz frequently catches the radio mid-dwell on another channel; `SCDynamicStore` reports the steady associated channel without oscillation.

### Unified `diting.app` bundle & LaunchServices TCC attribution

`helper/` builds a single universal2 Cocoa bundle (`diting.app`, bundle ID `dev.ccy.diting.desktop`, executable `diting-app`):

- Launched without CLI subcommands (`open helper/diting.app` or `/Applications/diting.app`), it runs as a single-instance `.accessory` macOS Menu Bar popover watching `~/.diting/daemon-status.json` via filesystem events (near-zero idle CPU).
- Invoked with a subcommand (`scan`, `connection`, `associate`, `ble-scan`, `camsnap`, `camstream`, `notify`, `*-status`), it runs headlessly without acquiring the Menu Bar single-instance lock. On macOS 26+, direct-exec child processes do not inherit a bundle's Location TCC grant from a terminal parent, so `scan` / `connection` re-launch through LaunchServices (`/usr/bin/open`) under an outer/inner handoff wrapper that traps `SIGTERM` cleanly.

### Cross-repo `companion-protocol` synchronization

This repository owns the canonical `companion-protocol` schemas, golden encrypted envelope fixtures, `manifest.json` SHA-256 hashes (`src/diting/companion/protocol/`), BLE decoder fixtures (`fixtures/ble-decoder-fixtures.json`), and vendor lookup tables (`src/diting/data/`). Whenever you modify any of them:

```bash
make sync-mobile         # regenerate manifest + copy artifacts into ../diting-mobile + run Flutter conformance_test.dart
make sync-mobile-check   # CI / pre-push read-only drift verification against ../diting-mobile
```
