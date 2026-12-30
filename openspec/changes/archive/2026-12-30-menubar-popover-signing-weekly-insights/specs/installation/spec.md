# installation Delta Specification

## ADDED Requirements

### Requirement: macOS app and frozen release builds SHALL support Developer ID signing, Hardened Runtime entitlements, and Apple notarization with ad-hoc fallback
`helper/build.sh` and `scripts/package_release.sh` SHALL resolve a `Developer ID Application` signing identity via `scripts/resolve_sign_id.py` when available locally (outside `CI` unless explicitly provided via `DITING_CODESIGN_IDENTITY`), while falling back cleanly to ad-hoc signing (`-`) when `DITING_ALLOW_ADHOC=1`, `DITING_CODESIGN_IDENTITY=-`, or no Developer ID identity is installed. When signing with a Developer ID identity, `diting.app` SHALL be signed with `--options runtime --timestamp` and `helper/diting.entitlements` (declaring camera, bluetooth, location, and Apple Events automation entitlements so TCC grants persist across upgrades by Developer ID Team Designated Requirement), without `--deep`. When notarization credentials (`DITING_NOTARY_PROFILE` or `DITING_NOTARY_KEY` + `DITING_NOTARY_KEY_ID` + `DITING_NOTARY_ISSUER`) are provided, `scripts/notarize_macos.py` SHALL submit the archive via `xcrun notarytool submit --wait`, staple the ticket to `diting.app` via `xcrun stapler staple`, and verify via `xcrun stapler validate` (failing closed when `DITING_REQUIRE_NOTARIZE=1` and credentials are missing or rejected).

#### Scenario: Developer ID identity resolved automatically on maintainer Mac
- **WHEN** `resolve_sign_id.py` runs outside `CI` with a valid `"Developer ID Application: ..."` identity in keychain output and `DITING_ALLOW_ADHOC` unset
- **THEN** it selects the matching Developer ID identity so `diting.app` is signed with Hardened Runtime and preserves macOS TCC permissions across upgrades

#### Scenario: Ad-hoc fallback for CI tests and contributor machines
- **WHEN** `DITING_ALLOW_ADHOC=1` or `DITING_CODESIGN_IDENTITY=-` or no Developer ID identity is present
- **THEN** `resolve_sign_id.py` returns an empty/ad-hoc identity and `helper/build.sh` produces a valid ad-hoc signed `diting.app`

#### Scenario: Notarization enforces Accepted status and stapled validation
- **WHEN** `notarize_macos.py` runs with valid notary credentials (or fails closed when `DITING_REQUIRE_NOTARIZE=1` lacks credentials)
- **THEN** it submits once to `notarytool`, retries `stapler staple` only on transient CloudKit `-1005` transport drops, and verifies the bundle with `xcrun stapler validate`
