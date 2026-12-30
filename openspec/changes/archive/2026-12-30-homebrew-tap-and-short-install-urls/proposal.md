## Why

Installing `diting` currently requires typing the full `raw.githubusercontent.com/chenchaoyi/diting/main/install.sh` URL (or prefixing a third-party `ghfast.top` proxy URL when `raw.githubusercontent.com` is blocked), and `diting` lacks a Homebrew Cask in `chenchaoyi/homebrew-tap`. To reach feature parity with `gtmux` and give macOS users idiomatic, memorable install channels, `diting` needs first-party short installer URLs (`https://ccy.dev/diting/install` and `https://ccy.pub/diting/install`) and an official Homebrew Cask (`brew install --cask chenchaoyi/tap/diting`) that installs both `diting` CLI and `diting.app` and stays automatically synchronized on tagged releases.

## What Changes

- **Homebrew Tap Cask (`chenchaoyi/tap/diting`) & Release Automation**:
  - Add `scripts/render_homebrew_cask.py` to deterministically render `Casks/diting.rb` (`brew style`-compliant Homebrew 7+ DSL installing both `diting` binary and `diting.app`, stripping `com.apple.quarantine`, and registering `uninstall quit: "dev.ccy.diting.desktop"` + `zap trash`) from release `SHASUMS256.txt`.
  - Wire `.github/workflows/release.yml` to automatically update `Casks/diting.rb` in `chenchaoyi/homebrew-tap` on tagged releases whenever `HOMEBREW_TAP_TOKEN` is configured (degrading cleanly when unset).
- **Homebrew-Aware `diting update` & First-Party Short Installer Fallback**:
  - Teach `src/diting/update.py` and `src/diting/cli/setup_cmd.py` to detect Homebrew Cask installations (`is_homebrew_install()`, `/Caskroom/diting/` in resolved executable path) so `diting update --check` points to `brew upgrade --cask diting` and `diting update` delegates to `brew upgrade --cask diting` instead of creating a duplicate install under `~/.local/share/diting/`.
  - Append first-party `https://ccy.dev/diting/install` and `https://ccy.pub/diting/install` fallback candidates in `update.run_installer()` when tag-pinned `raw.githubusercontent.com` and proxy attempts fail on `chenchaoyi/diting`.
- **Documentation & Installer UX**:
  - Update `install.sh`, `README.md`, `docs/zh/README.md`, `docs/RELEASE.md`, `docs/zh/RELEASE.md`, `tests/TESTING.md`, and `docs/zh/TESTING.md` to document `curl -fsSL https://ccy.dev/diting/install | bash`, `brew install --cask chenchaoyi/tap/diting`, and CN mirror options.

## Capabilities

### Modified Capabilities
- `installation`: Document first-party short installer endpoints (`ccy.dev/diting/install`, `ccy.pub/diting/install`), Homebrew Cask (`chenchaoyi/tap/diting`) rendering & release workflow automation, and Homebrew-aware `diting update` delegation.

## Surfaces

- **CLI**: `diting update` detects Homebrew Cask installations (`Caskroom/diting/`) and delegates upgrades to `brew upgrade --cask diting`; `run_installer` gains `ccy.dev`/`ccy.pub` fallback URLs.
- **TUI**: Unchanged (launches seamlessly from `/opt/homebrew/bin/diting`, `/usr/local/bin/diting`, or `~/.local/bin/diting`).
- **Daemon**: Unchanged (`launchd` `ProgramArguments` binds `sys.executable`, working identically across Homebrew Cask and script installs).
- **Menu Bar**: Installed at `/Applications/diting.app` under Homebrew Cask (where `resolveDitingCLI()` prefers `/opt/homebrew/bin/diting` and `/usr/local/bin/diting`) or `~/Library/Application Support/diting/diting.app` under `install.sh`.
- **Relay**: Unchanged.
- **Mobile**: Unchanged.

## Impact

- New script: `scripts/render_homebrew_cask.py`.
- Updated files: `.github/workflows/release.yml`, `install.sh`, `src/diting/update.py`, `src/diting/cli/setup_cmd.py`, `src/diting/i18n.py`, `README.md`, `docs/zh/README.md`, `docs/RELEASE.md`, `docs/zh/RELEASE.md`, `tests/TESTING.md`, `docs/zh/TESTING.md`.
