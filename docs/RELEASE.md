# Releasing diting

How to cut a new version that the curl-bash one-liner installs.

> Chinese mirror: [`docs/zh/RELEASE.md`](zh/RELEASE.md). Edits to
> either file MUST land with a matching edit to the other.

## What gets released

Each tagged version produces these release assets on GitHub:

| Asset | Built by | Consumed by |
|---|---|---|
| `diting-X.Y.Z-darwin-arm64.tar.gz` | `macos-14` runner (native) | install.sh on Apple Silicon |
| `diting-X.Y.Z-darwin-x86_64.tar.gz` | `macos-14` runner under Rosetta 2 | install.sh on Intel |
| `<arch>.tar.gz.sha256` (×2) | `package_release.sh` (one per arch) | sidecar, aggregated by `shasums` job |
| `SHASUMS256.txt` | `shasums` job after both arch builds | install.sh SHA verification |

Both arches are built from the **same** `macos-14` (arm64) runner.
The Swift helper is built once as a universal2 binary (one Mach-O
with both arm64 and x86_64 slices) and shipped inside both
tarballs. The PyInstaller-frozen Python is arch-specific and gets
built twice: natively for arm64, under Rosetta 2 (`arch -x86_64`)
for x86_64. See the `build` job in `.github/workflows/release.yml`
for the full sequence.

Each tarball contains a PyInstaller-frozen `diting` binary plus a
copy of the universal2 Swift Menu Bar & helper bundle (`diting.app`).
Layout:

```
diting-X.Y.Z/
├── bin/diting             # relative symlink → libexec/diting/diting
├── libexec/diting/        # PyInstaller --onedir output
│   ├── diting
│   └── _internal/
└── share/diting.app/
```

## Developer ID signing & Apple notarization

Local builds outside `CI` auto-detect an installed
`"Developer ID Application: ..."` identity via
`scripts/resolve_sign_id.py` and sign `diting.app` (with
`helper/diting.entitlements`) and frozen PyInstaller binaries (with
`scripts/pyinstaller.entitlements`) under Hardened Runtime (`--options
runtime --timestamp`). Signing with a stable Developer ID Team identity
anchors macOS TCC grants (Location Services, Bluetooth, Camera,
Notifications) to the Team Designated Requirement so upgrades preserve
permissions without re-prompting. Pass `DITING_ALLOW_ADHOC=1` or
`DITING_CODESIGN_IDENTITY=-` to force ad-hoc signing.

For GitHub Actions tagged releases, configure five repository secrets to
enable automatic Developer ID signing, Apple `notarytool` submission,
and `stapler` ticket stapling:
`MACOS_CERT_P12` (base64 `.p12`), `MACOS_CERT_PASSWORD`,
`MACOS_NOTARY_KEY_P8` (base64 App Store Connect `.p8`),
`MACOS_NOTARY_KEY_ID`, and `MACOS_NOTARY_ISSUER`. Locally, set
`DITING_NOTARY_PROFILE` (or `DITING_NOTARY_KEY` / `_KEY_ID` / `_ISSUER`)
before running `helper/build.sh` or `scripts/package_release.sh`.

## Homebrew Tap & Short Installer URLs

- **Homebrew Tap (`chenchaoyi/homebrew-tap` → `brew install --cask chenchaoyi/tap/diting`)**:
  - `scripts/render_homebrew_cask.py` renders `Casks/diting.rb` from the release `SHASUMS256.txt`, installing both `diting.app` (`/Applications/diting.app`) and the `diting` CLI binary.
  - Set the `HOMEBREW_TAP_TOKEN` repository secret (PAT with write access to `chenchaoyi/homebrew-tap`) so `.github/workflows/release.yml` automatically commits and pushes `Casks/diting.rb` on every stable `v*` tag push.
- **Short `curl` endpoints (`https://ccy.dev/diting/install` & `https://ccy.pub/diting/install`)**:
  - Whenever `install.sh` itself changes on `main`, re-sync the provenance-pinned static copy in `chenchaoyi/ccy.dev` via `node scripts/sync-diting-installer.mjs /path/to/diting <40-char-commit>` and deploy `ccy.dev` / `ccy.pub`. Routine `vX.Y.Z` tags that do not alter `install.sh` require no website sync.

## Cutting a release

1. **Bump the version.** Edit `pyproject.toml` `version = "X.Y.Z"`
   and `uv.lock` (run `uv sync` to refresh). Commit on `main` —
   per the v0.9.0 CHANGELOG policy the release notes are derived
   from the OpenSpec archive at release time, not per-PR.

2. **Tag.**
   ```bash
   git tag -a vX.Y.Z -m "release X.Y.Z"
   git push origin vX.Y.Z
   ```
   The tag push triggers `.github/workflows/release.yml`.

3. **Watch the workflow.** The single `build` job on `macos-14`
   produces both arches: builds the universal2 helper once,
   PyInstaller-freezes Python natively for arm64, then again under
   Rosetta 2 for x86_64. Both tarballs + their `.sha256` sidecars
   are uploaded to the release. The `shasums` job runs after,
   pulls the tarballs back down via `gh release download`, computes
   `SHASUMS256.txt`, and uploads it as a sibling asset.

4. **Smoke-test the install.** On a clean macOS account (or a Mac
   without the source tree), run:
   ```bash
   DITING_VERSION=vX.Y.Z curl -fsSL https://raw.githubusercontent.com/chenchaoyi/diting/main/install.sh | bash
   diting --help
   diting
   ```
   First launch should prompt for Location Services and Bluetooth.

5. **Update the GitHub Release notes** (web UI). Pull bullets from
   the merged OpenSpec proposals under
   `openspec/changes/archive/<since-last-tag>/`. Group as
   Added / Changed / Fixed / Removed.

6. **Deliver a Structured Release Test Report (mandatory).** Every release
   (Desktop `vX.Y.Z`, Relay deploy, or paired Mobile cut) MUST publish a
   structured test report using the exact schema below (in the release summary
   and/or GitHub Release notes):

   ```markdown
   ## Release Test Report — vX.Y.Z

   ### 1. Executive Verdict
   - **Verdict**: GO / NO-GO
   - **Version / Commit / Tag**: `vX.Y.Z` (`<sha>`)
   - **Artifacts Verified**: arm64 tarball (`sha256`), x86_64 tarball (`sha256`), universal2 bundle, Relay version ID (if deployed)
   - **Known Limits / Untested Boundaries**: (e.g. Intel Rosetta hardware, physical iPhone TCC prompt)

   ### 2. Changes & Risk Matrix
   | PR / OpenSpec | Surfaces Affected | Risk Level | Mitigation / Guard |
   |---|---|---|---|

   ### 3. Test Cases & Class-Wide Regression Guards
   - **New / Updated Feature Cases**: module + test function names (`tests/TESTING.md` rows)
   - **Discovered Bugs → Regression Guards & Class-Wide Sweeps**:
     | Discovered Defect | Root-Cause Pattern | Targeted Test (+ Mutation Sanity) | Class-Wide Sweep Scope & Parameterized Guard |
     |---|---|---|---|

   ### 4. Reproducible Execution Evidence
   | Check | Command / CI Run | Result & Counts | Timestamp |
   |---|---|---|---|
   | Lint + Design + OpenSpec | `make design-check && make lint` | PASS | YYYY-MM-DD HH:MM |
   | Python Suite (EN + ZH) | `make test-all` | X passed, 0 failed | YYYY-MM-DD HH:MM |
   | Relay Worker Suite | `make relay-test` | X passed, 0 failed | YYYY-MM-DD HH:MM |
   | TUI Regression Snapshots | `make test-system` | 16/16 scenarios, 48/48 asserts | YYYY-MM-DD HH:MM |
   | Protocol Sync (if changed) | `make sync-mobile-check` | 0 drifted files | YYYY-MM-DD HH:MM |
   | CI Release Workflow | GitHub Actions Run `#<id>` | success | YYYY-MM-DD HH:MM |
   | Post-Install Live Smoke | installed `diting --version`, `setup --json`, `status`, `scan`, `checkup`, `stream`+`analyze` (EN+ZH) | PASS (summary) | YYYY-MM-DD HH:MM |
   ```

## Manual / dry-run builds

To verify the frozen-binary build without cutting a real tag,
trigger the workflow manually via `workflow_dispatch`:

- Actions tab → **release** → **Run workflow**
- Set `version` to e.g. `v0.10.0-rc1`
- Tarballs upload as workflow artefacts (NOT release assets) so
  you can inspect them in isolation.

Local arm64-only dry-run:

```bash
uv sync --group release
bash scripts/package_release.sh 0.10.0-rc1
# produces dist/diting-0.10.0-rc1-darwin-arm64.tar.gz
```

## Troubleshooting

- **PyInstaller misses a pyobjc framework.** Add another
  `--collect-all pyobjc_framework_<Name>` line to
  `scripts/build_frozen.py`. The frozen binary will fail to import
  the missing framework at first run if a `--collect-all` is
  absent.

- **Helper bundle Gatekeeper warning persists** after install.sh.
  Confirm `xattr -dr com.apple.quarantine` ran successfully (you
  can re-run `xattr` manually on the installed bundle). Long-term
  fix is Phase 3 of the install plan: Apple Developer signing +
  notarization. Until then the warning fires only once per
  cdhash — re-installing the same release doesn't re-trigger it.

- **`macos-13` runner queue.** As of v1.0.8 (2026-05-13) the
  workflow no longer uses `macos-13` at all. Both arches build on a
  single `macos-14` (arm64) runner; the helper goes universal2 and
  the frozen Python is built twice (native + Rosetta). If GitHub
  ever retires the arm64 hosted runners too, point the workflow at
  the current `macos-N` arm64 tier; the Rosetta 2 step keeps
  working as long as Apple ships Rosetta.

- **Upgrade users get re-prompted for Location and Bluetooth after a
  release.** Expected when the helper bundle's cdhash changes —
  macOS TCC keys grants by cdhash. The release notes should call this
  out explicitly when the bundle gains a new file (e.g. v1.0.x
  shipped `AppIcon.icns` for the first time, bumping the cdhash).
  Future installs of the same release at the same path retain grants.

- **`diting` (installed) hangs at "需要以下权限：定位服务" while
  `uv run diting` works.** This is the macOS 26 TCC-vs-LaunchServices
  asymmetry — pinned by the v1.0.7 fix. If you regress it (e.g. by
  simplifying the helper's `scan` subcommand back to a single
  direct-exec subprocess), the symptom returns. Recipe to verify the
  fix is intact:
  ```bash
  rm -rf ~/Library/Application\ Support/diting/diting-tianer.app
  cp -R helper/diting-tianer.app ~/Library/Application\ Support/diting/diting-tianer.app
  pkill -f diting-tianer; sleep 10
  ~/Library/Application\ Support/diting/diting-tianer.app/Contents/MacOS/diting-tianer scan \
    | python3 -c "import sys,json;n=json.load(sys.stdin)['networks'];print(f'with_bssid={sum(1 for r in n if r.get(\"bssid\"))}')"
  ```
  Must print `with_bssid=>0`. If it prints `with_bssid=0`, the
  LaunchServices outer/inner split in
  `helper/Sources/diting-tianer/main.swift:runScanAndDumpJSON` has
  been broken. See the function's leading comment for the full
  background — direct-exec subprocesses don't inherit the bundle's
  Location TCC grant on macOS 26, so the helper has to re-launch
  itself via `/usr/bin/open` to be LaunchServices-attributed.
