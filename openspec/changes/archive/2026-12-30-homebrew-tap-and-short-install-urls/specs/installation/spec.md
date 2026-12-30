## ADDED Requirements

### Requirement: Official short installer URLs and Homebrew Cask distribution
`diting` SHALL support installation via first-party short installer URLs (`https://ccy.dev/diting/install` and, when mirrored, `https://ccy.pub/diting/install`) as well as the `chenchaoyi/tap` Homebrew Cask (`brew install --cask chenchaoyi/tap/diting`).

`scripts/render_homebrew_cask.py` SHALL deterministically generate a `brew style`-compliant `Casks/diting.rb` file from a semantic version and `SHASUMS256.txt` (or explicit `arm64` and `x86_64` SHA-256 digests) that installs both `diting.app` (`app "diting-#{version}/share/diting.app"`) and the `diting` CLI (`binary "diting-#{version}/libexec/diting/diting", target: "diting"`), strips `com.apple.quarantine` in `postflight_steps`, and declares `uninstall quit: "dev.ccy.diting.desktop"`. On tagged GitHub Releases (`v*`), `.github/workflows/release.yml` SHALL update `Casks/diting.rb` in `chenchaoyi/homebrew-tap` when `HOMEBREW_TAP_TOKEN` is configured, and SHALL skip cleanly without failing the release when `HOMEBREW_TAP_TOKEN` is unset.

When `diting` is installed via Homebrew Cask (`/Caskroom/diting/` in the resolved executable path), `diting update` SHALL detect Homebrew ownership and delegate upgrades to `brew upgrade --cask diting` rather than installing a duplicate copy into `~/.local/share/diting/`.

#### Scenario: Rendering Homebrew Cask from SHASUMS256.txt
- **WHEN** `python3 scripts/render_homebrew_cask.py --version 3.0.0 --shasums-file SHASUMS256.txt` runs with valid `darwin-arm64` and `darwin-x86_64` SHA-256 entries
- **THEN** it emits a valid Ruby `cask "diting"` definition pinning both SHA-256 digests, `app`, `binary`, `postflight_steps`, and `uninstall quit: "dev.ccy.diting.desktop"`

#### Scenario: Rendering fails closed on missing or malformed SHA-256 digest
- **WHEN** `SHASUMS256.txt` omits either architecture or contains a non-64-hex digest
- **THEN** `scripts/render_homebrew_cask.py` exits non-zero without writing partial output

#### Scenario: `diting update` under a Homebrew Cask installation
- **WHEN** `diting update` runs from a frozen binary resolved under `/opt/homebrew/Caskroom/diting/3.0.0/diting-3.0.0/libexec/diting/diting` and a newer release is available
- **THEN** `diting update --check` instructs the user to run `brew upgrade --cask diting`, and `diting update` invokes `brew upgrade --cask diting` instead of `install.sh`
