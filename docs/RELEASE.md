<sub>**English** · [中文](zh/RELEASE.md)</sub>

# Releasing diting

How to cut, notarize, verify, and publish a `diting` release across GitHub Releases, the short `curl` installer endpoints (`ccy.dev` / `ccy.pub`), and `chenchaoyi/homebrew-tap`.

> **Chinese mirror**: [`docs/zh/RELEASE.md`](zh/RELEASE.md). Edits to
> either file MUST land with a matching edit to the other in the same PR.

## Release artifacts & channels

Pushing a git tag `vX.Y.Z` triggers `.github/workflows/release.yml`, producing:

| Asset / Channel | Built / updated by | Consumed by |
|---|---|---|
| `diting-X.Y.Z-darwin-arm64.tar.gz` | `macos-15` runner (native arm64 + notarized universal2 `diting.app`) | `install.sh` & Homebrew Cask on Apple Silicon |
| `diting-X.Y.Z-darwin-x86_64.tar.gz` | `macos-15` runner under Rosetta 2 (`arch -x86_64` + same universal2 `diting.app`) | `install.sh` & Homebrew Cask on Intel Macs |
| `SHASUMS256.txt` (+ `.sha256` sidecars) | `release.yml` atomic checksum step | `install.sh` SHA-256 verification & Homebrew Cask rendering |
| `chenchaoyi/homebrew-tap` (`Casks/diting.rb`) | `scripts/render_homebrew_cask.py` + `HOMEBREW_TAP_TOKEN` step in `release.yml` | `brew install --cask chenchaoyi/tap/diting` & `diting update` |
| `https://ccy.dev/diting/install` & `https://ccy.pub/diting/install` | Provenance-pinned `install.sh` hosted on `ccy.dev` (Cloudflare) & `ccy.pub` (mainland China edge) | One-line `curl -fsSL ... \| bash` installs and standalone `diting update` |

Both architectures build inside one `macos-15` job so the universal2 `diting.app` bundle is compiled, Developer-ID-signed, Apple-notarized, and stapled **once**, guaranteeing identical bundle signatures across arm64 and x86_64 tarballs:

```
diting-X.Y.Z/
├── bin/diting             # relative symlink → ../libexec/diting/diting
├── libexec/diting/        # PyInstaller --onedir frozen CLI (Developer ID signed & notarized)
│   ├── diting
│   └── _internal/
└── share/diting.app/      # universal2 Menu Bar & macOS TCC bundle (Developer ID signed, notarized & stapled)
```

## Developer ID signing & Apple notarization

- **Local builds (`helper/build.sh` & `scripts/package_release.sh`)**: `scripts/resolve_sign_id.py` auto-detects `"Developer ID Application: ..."` in Keychain and signs `diting.app` (`helper/diting.entitlements`) and frozen PyInstaller binaries (`scripts/pyinstaller.entitlements`) inside-out under Hardened Runtime (`--options runtime --timestamp`). Anchoring the signature to a stable Apple Developer Team identity (`Team 2337SY8FRT`) preserves macOS TCC permissions (Location Services, Bluetooth, Camera, Notifications) across upgrades without re-prompting. Pass `DITING_ALLOW_ADHOC=1` or `DITING_CODESIGN_IDENTITY=-` to force ad-hoc signing on machines without a Developer ID certificate.
- **GitHub Actions cloud signing & notarization**: Six repository secrets on `chenchaoyi/diting` drive fully automated CI signing, Apple `notarytool` submission, `xcrun stapler` ticket stapling, and Homebrew Tap publishing:
  - `MACOS_CERT_P12` (base64-encoded Developer ID `.p12` bundle)
  - `MACOS_CERT_PASSWORD` (`.p12` import password)
  - `MACOS_NOTARY_KEY_P8` (base64-encoded App Store Connect API `.p8` key)
  - `MACOS_NOTARY_KEY_ID` (App Store Connect Key ID)
  - `MACOS_NOTARY_ISSUER` (App Store Connect Issuer UUID)
  - `HOMEBREW_TAP_TOKEN` (fine-grained PAT with `contents:write` on `chenchaoyi/homebrew-tap`)

## Homebrew Tap & short installer endpoints

- **Homebrew Tap (`chenchaoyi/homebrew-tap`)**: Automatically updated on every stable `v*` tag push (pre-release tags containing `-` skip Tap auto-publishing). Verify locally with `brew style Casks/diting.rb` and `brew info --cask chenchaoyi/tap/diting`.
- **Short `curl` endpoints (`ccy.dev` & `ccy.pub`)**: `install.sh` resolves the latest GitHub Release dynamically at runtime, so routine `vX.Y.Z` tags need **no** website redeploy. Only when `install.sh` itself changes on `main`, sync its provenance-pinned copy in `chenchaoyi/ccy.dev` (`node scripts/sync-diting-installer.mjs /path/to/diting <40-char-sha>`) and deploy both `ccy.dev` and `ccy.pub` (`./scripts/deploy-cn.sh`).

## Cutting a release

> **Autonomous execution**: Agents execute all steps below end-to-end without pausing for intermediate confirmation once CI gates are green (including `relay/` deploys when `relay/src/` or `relay/migrations/` changed and `ccy.dev`/`ccy.pub` installer syncs when `install.sh` changed), while preserving existing access and audience policies.

1. **Prepare the release PR (`chore/release-vX.Y.Z`).**
   - Bump `version = "X.Y.Z"` in `pyproject.toml` and run `uv sync` to update `uv.lock`.
   - Compile user-facing release notes from archived OpenSpec changes (`openspec/changes/archive/`) into `CHANGELOG.md` and `docs/zh/CHANGELOG.md` (`Added` / `Changed` / `Fixed` / `Removed`).
   - Run `make check`, open the PR, wait for green CI, and squash-merge to `main`.

2. **Tag & push.**
   ```bash
   git checkout main && git pull --ff-only
   git tag -a vX.Y.Z -m "diting vX.Y.Z"
   git push origin vX.Y.Z
   ```

3. **Monitor `.github/workflows/release.yml`.**
   ```bash
   gh run watch --exit-status
   ```
   Confirm `verify-linux`, `build` (including `Configure Developer ID signing & notarization`, `Build Swift helper (universal2)`, arm64 + x86_64 packaging, `SHASUMS256.txt` upload, and `Publish Homebrew cask to chenchaoyi/homebrew-tap`) all succeed.

4. **Verify notarization & live install smoke.**
   ```bash
   curl -fsSL https://ccy.dev/diting/install | bash   # or https://ccy.pub/diting/install in mainland China
   codesign --verify --strict --verbose=2 "$HOME/Library/Application Support/diting/diting.app"
   xcrun stapler validate "$HOME/Library/Application Support/diting/diting.app"
   spctl -a -vvv "$HOME/Library/Application Support/diting/diting.app"   # expect: accepted / source=Notarized Developer ID
   diting --version
   diting setup --json
   diting status --json
   diting daemon status --json
   ```

5. **Publish GitHub Release notes & Structured Release Test Report (mandatory).**
   Every release (Desktop `vX.Y.Z`, Relay deploy, or paired Mobile cut) MUST deliver a structured Release Test Report using this exact schema:

   ```markdown
   ## Release Test Report — vX.Y.Z

   ### 1. Executive Verdict
   - **Verdict**: GO / NO-GO
   - **Version / Commit / Tag**: `vX.Y.Z` (`<sha>`)
   - **Artifacts Verified**: arm64 tarball (`sha256`), x86_64 tarball (`sha256`), notarized universal2 `diting.app`, Homebrew Tap commit, Relay version ID (if deployed)
   - **Known Limits / Untested Boundaries**: (e.g. physical Intel Mac hardware, physical iPhone first-install TCC prompt)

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
   | CI Release & Notarization | GitHub Actions Run `#<id>` | success (`Notarized Developer ID`) | YYYY-MM-DD HH:MM |
   | Post-Install Live Smoke | installed `diting --version`, `spctl`, `setup --json`, `status`, `scan`, `checkup`, `report`, `daemon status` | PASS | YYYY-MM-DD HH:MM |
   ```

## Manual / dry-run packaging

- **Cloud dry-run (`workflow_dispatch`)**: Trigger **Actions → release → Run workflow** with `version = v3.2.0-rc1`. Artifacts upload to the workflow run without creating a public release or touching `chenchaoyi/homebrew-tap`.
- **Local arm64 dry-run**:
  ```bash
  uv sync --group release
  bash scripts/package_release.sh 3.2.0-rc1
  # outputs dist/diting-3.2.0-rc1-darwin-arm64.tar.gz
  ```

## Troubleshooting

- **PyInstaller misses a newly added PyObjC framework.** Add `--collect-all pyobjc_framework_<Name>` to `scripts/build_frozen.py` and re-test the frozen binary (`dist/diting-*/bin/diting status --json`).
- **Apple `notarytool` rejects a build.** Fetch the detailed JSON log via `xcrun notarytool log <submission-id> --key ... --key-id ... --issuer ...`. Every Mach-O binary, `.dylib`, and `.so` inside both `diting.app` and `libexec/diting/_internal/` must carry Hardened Runtime (`--options runtime`) and a secure `--timestamp`.
- **Local contributor build resets TCC permissions while official releases do not.** Expected if the contributor machine lacks a Developer ID certificate and falls back to ad-hoc signing (`codesign -s -`), which changes `cdhash` on every rebuild. Re-run `diting setup` once after local `make helper`.
- **Installed `diting` sees redacted BSSIDs while `uv run diting` works (macOS 26 LaunchServices attribution).** Direct-exec child processes on macOS 26 do not inherit `diting.app`'s Location TCC grant unless re-launched via `/usr/bin/open` (`helper/Sources/diting-tianer/WiFiScan.swift`). Verify with:
  ```bash
  "$HOME/Library/Application Support/diting/diting.app/Contents/MacOS/diting-app" scan \
    | python3 -c "import sys,json;n=json.load(sys.stdin)['networks'];print('with_bssid=',sum(1 for r in n if r.get('bssid')))"
  ```
  Must print `with_bssid= >0` when associated/in range of Wi-Fi APs.
