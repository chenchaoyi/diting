#!/usr/bin/env bash
# Build diting.app from Swift source.
#
# Output: helper/diting.app — unified macOS Menu Bar app, TCC permission
# onboarding window, and headless CoreWLAN / CoreBluetooth / AVFoundation
# sidecar for diting CLI, TUI, and daemon.
#
# Code signing & notarization (Direction A):
# - Outside CI, auto-resolves an installed "Developer ID Application: ..."
#   identity via `scripts/resolve_sign_id.py` and signs with Hardened Runtime
#   (`--options runtime --timestamp --entitlements diting.entitlements`) so
#   macOS TCC permissions persist permanently across upgrades.
# - Set `DITING_ALLOW_ADHOC=1` or `DITING_CODESIGN_IDENTITY=-` to force ad-hoc.
# - When `DITING_NOTARY_PROFILE` or `DITING_NOTARY_KEY` / `_KEY_ID` / `_ISSUER`
#   are present, automatically notarizes and staples `diting.app`.

set -euo pipefail

cd "$(dirname "$0")"
REPO_ROOT="$(cd .. && pwd)"

readonly BUNDLE="diting.app"
readonly BIN_NAME="diting-app"
readonly ENTITLEMENTS="diting.entitlements"
readonly PLIST_HASH_FILE=".build/info_plist.sha256"
readonly CUR_PLIST_HASH="$(shasum -a 256 Info.plist | awk '{print $1}')"
OLD_PLIST_HASH=""
if [ -f "$PLIST_HASH_FILE" ]; then
    OLD_PLIST_HASH="$(cat "$PLIST_HASH_FILE" 2>/dev/null || true)"
fi

echo "==> swift build -c release"
if [ "${DITING_HELPER_UNIVERSAL:-}" = "1" ]; then
    readonly BIN_PATH=".build/apple/Products/Release/$BIN_NAME"
    if [ -f "$BIN_PATH" ] && { [ Info.plist -nt "$BIN_PATH" ] || [ "$CUR_PLIST_HASH" != "$OLD_PLIST_HASH" ]; }; then
        rm -f "$BIN_PATH" \
            ".build/arm64-apple-macosx/release/$BIN_NAME" \
            ".build/x86_64-apple-macosx/release/$BIN_NAME"
    fi
    echo "==> universal2 build (arm64 + x86_64)"
    swift build -c release --arch arm64 --arch x86_64 --product "$BIN_NAME"
else
    readonly BIN_PATH=".build/release/$BIN_NAME"
    if [ -f "$BIN_PATH" ] && { [ Info.plist -nt "$BIN_PATH" ] || [ "$CUR_PLIST_HASH" != "$OLD_PLIST_HASH" ]; }; then
        rm -f "$BIN_PATH" \
            ".build/arm64-apple-macosx/release/$BIN_NAME" \
            ".build/x86_64-apple-macosx/release/$BIN_NAME"
    fi
    swift build -c release --product "$BIN_NAME"
fi
mkdir -p .build
printf '%s\n' "$CUR_PLIST_HASH" > "$PLIST_HASH_FILE"
if [ ! -f "$BIN_PATH" ]; then
    echo "build failed: $BIN_PATH does not exist" >&2
    exit 1
fi

echo "==> assembling $BUNDLE"
STAGE="${BUNDLE}.tmp.$$"
cleanup_stage() {
    rm -rf "$STAGE" "${STAGE}-notarize.zip"
}
trap cleanup_stage EXIT

rm -rf "$STAGE"
mkdir -p "$STAGE/Contents/MacOS"
mkdir -p "$STAGE/Contents/Resources"
cp Info.plist "$STAGE/Contents/Info.plist"
cp "$BIN_PATH" "$STAGE/Contents/MacOS/$BIN_NAME"
chmod +x "$STAGE/Contents/MacOS/$BIN_NAME"

if [ -d Resources/AppIcon.iconset ]; then
    echo "==> iconutil --convert icns"
    iconutil --convert icns \
        Resources/AppIcon.iconset \
        --output "$STAGE/Contents/Resources/AppIcon.icns"
else
    echo "warn: Resources/AppIcon.iconset not found; bundle will use" \
         "the generic .app icon" >&2
fi

for lproj in Resources/*.lproj; do
    if [ -d "$lproj" ]; then
        cp -R "$lproj" "$STAGE/Contents/Resources/"
    fi
done

IFS=$'\t' read -r SIGN_SOURCE SIGN_ID < <(python3 "$REPO_ROOT/scripts/resolve_sign_id.py" --describe)
if [ -n "$SIGN_ID" ]; then
    echo "==> code signing ($SIGN_SOURCE: $SIGN_ID, hardened runtime + entitlements)"
    # Sign inner executable before outer bundle; avoid `--deep`.
    codesign --force --options runtime --entitlements "$ENTITLEMENTS" --timestamp \
        --sign "$SIGN_ID" "$STAGE/Contents/MacOS/$BIN_NAME"
    codesign --force --options runtime --entitlements "$ENTITLEMENTS" --timestamp \
        --sign "$SIGN_ID" "$STAGE"
    codesign --verify --strict --verbose=2 "$STAGE"

    HAS_NOTARY="0"
    if [ -n "${DITING_NOTARY_PROFILE:-}" ]; then
        HAS_NOTARY="1"
    elif [ -n "${DITING_NOTARY_KEY:-}" ] && [ -n "${DITING_NOTARY_KEY_ID:-}" ] && [ -n "${DITING_NOTARY_ISSUER:-}" ]; then
        HAS_NOTARY="1"
    fi

    if [ "$HAS_NOTARY" = "0" ] && [ "${DITING_REQUIRE_NOTARIZE:-0}" = "1" ]; then
        echo "DITING_REQUIRE_NOTARIZE=1 but notarization credentials are incomplete" >&2
        exit 1
    fi
    if [ "$HAS_NOTARY" = "1" ]; then
        echo "==> notarizing + stapling $BUNDLE"
        ditto -c -k --keepParent "$STAGE" "${STAGE}-notarize.zip"
        python3 "$REPO_ROOT/scripts/notarize_macos.py" \
            --archive "${STAGE}-notarize.zip" \
            --bundle "$STAGE"
        rm -f "${STAGE}-notarize.zip"
    fi
else
    if [ "${DITING_REQUIRE_NOTARIZE:-0}" = "1" ]; then
        echo "DITING_REQUIRE_NOTARIZE=1 requires a Developer ID identity (got ad-hoc)" >&2
        exit 1
    fi
    echo "==> code signing (ad-hoc, entitlements)"
    codesign --force --entitlements "$ENTITLEMENTS" --sign - "$STAGE/Contents/MacOS/$BIN_NAME"
    codesign --force --entitlements "$ENTITLEMENTS" --sign - "$STAGE"
    codesign --verify --strict "$STAGE"
fi

# Atomically swap the signed staging bundle into place so a mid-build failure
# never leaves a broken or unsigned bundle on disk.
rm -rf "${BUNDLE}.old"
if [ -d "$BUNDLE" ]; then
    mv "$BUNDLE" "${BUNDLE}.old"
fi
if ! mv "$STAGE" "$BUNDLE"; then
    if [ -d "${BUNDLE}.old" ]; then
        mv "${BUNDLE}.old" "$BUNDLE" || true
    fi
    exit 1
fi
rm -rf "${BUNDLE}.old"

echo
echo "Built $(pwd)/$BUNDLE"
