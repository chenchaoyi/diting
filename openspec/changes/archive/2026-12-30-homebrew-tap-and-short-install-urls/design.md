## Context

`gtmux` distributes on macOS via two complementary channels:
1. First-party short `curl` URLs (`https://ccy.dev/gtmux/install` and `https://ccy.pub/gtmux/install`) synced from an exact reviewed source commit with SHA-256 provenance.
2. `chenchaoyi/homebrew-tap` Casks (`brew install --cask chenchaoyi/tap/...`) automatically updated by `.github/workflows/release.yml` using `HOMEBREW_TAP_TOKEN`.

Unlike `gtmux` (which splits a pure-Go CLI tarball and a separate `Gtmux.app` zip), `diting`'s per-arch release tarball (`diting-X.Y.Z-darwin-{arm64,x86_64}.tar.gz`) already bundles **both** the PyInstaller `--onedir` CLI (`libexec/diting/diting`) and the universal2 `diting.app` (`share/diting.app`).

## Goals / Non-Goals

**Goals:**
- Ship a single unified Homebrew Cask `Casks/diting.rb` in `chenchaoyi/homebrew-tap` so `brew install --cask chenchaoyi/tap/diting` installs both `/opt/homebrew/bin/diting` (or `/usr/local/bin/diting`) and `/Applications/diting.app` in one command.
- Enforce Homebrew 7.x `brew style` cleanliness (`arch arm: "arm64", intel: "x86_64"`, `postflight_steps`, platform-neutral `desc`, frozen string literal header) via a tested Python generator `scripts/render_homebrew_cask.py`.
- Prevent split-brain self-updates by detecting Homebrew `Caskroom/diting/` paths in `diting update` and delegating to `brew upgrade --cask diting`.
- Support `https://ccy.dev/diting/install` (and `https://ccy.pub/diting/install` once mirrored) as first-party short URLs and fallback installer sources.

**Non-Goals:**
- Splitting `diting` and `diting.app` into two separate Casks (`diting` CLI requires `diting.app` for macOS Location/Bluetooth TCC permissions, so shipping them together in one Cask guarantees version lockstep).

## Decisions

1. **Single Cask (`cask "diting"`) with `app` + `binary`**:
   - Homebrew Cask natively supports pairing `app "diting-#{version}/share/diting.app"` and `binary "diting-#{version}/libexec/diting/diting", target: "diting"` in one Cask.
   - `_helper.find_helper()` already searches `/Applications/diting.app`, and `MenuBarController.resolveDitingCLI()` prefers `/opt/homebrew/bin/diting` & `/usr/local/bin/diting` when running from `/Applications/diting.app`.

2. **Homebrew Cask ownership detection in `src/diting/update.py`**:
   - `is_homebrew_install()` resolves `Path(sys.executable).resolve().as_posix()` and checks for `"/Caskroom/diting/"`. Because Homebrew symlinks `/opt/homebrew/bin/diting` into `/opt/homebrew/Caskroom/diting/<ver>/...`, `Path.resolve()` deterministically identifies Homebrew installs across Apple Silicon, Intel, and custom Homebrew prefixes.
   - `--json` output shape (`{"current", "latest", "update_available"}`) remains strictly unchanged to preserve existing CLI/agent contracts.
