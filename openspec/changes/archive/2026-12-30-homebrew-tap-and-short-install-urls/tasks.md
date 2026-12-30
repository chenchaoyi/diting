## 1. Homebrew Cask Renderer & Release Workflow

- [x] 1.1 Create `scripts/render_homebrew_cask.py` with fail-closed SHA-256 / version validation and Homebrew 7+ `brew style`-compliant `Casks/diting.rb` generation.
- [x] 1.2 Add automated `chenchaoyi/homebrew-tap` publish step to `.github/workflows/release.yml` gated on `github.event_name == 'push'` and `HOMEBREW_TAP_TOKEN`.

## 2. Homebrew-Aware Self-Update & Short Installer Fallback

- [x] 2.1 Add `is_homebrew_install()`, `run_homebrew_upgrade()`, and `ccy.dev`/`ccy.pub` installer fallback candidates to `src/diting/update.py`.
- [x] 2.2 Update `src/diting/cli/setup_cmd.py` (`_run_update`) and `src/diting/i18n.py` (EN/ZH parity) to delegate Homebrew Cask upgrades to `brew upgrade --cask diting`.

## 3. Documentation & Regression Tests

- [x] 3.1 Update `install.sh`, `README.md`, `docs/zh/README.md`, `docs/RELEASE.md`, `docs/zh/RELEASE.md`, `tests/TESTING.md`, and `docs/zh/TESTING.md`.
- [x] 3.2 Add unit and regression tests in `tests/test_homebrew_and_short_install.py` (including Ruby syntax validation and Homebrew `diting update` delegation) and pass `make check`.
