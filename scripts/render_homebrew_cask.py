#!/usr/bin/env python3
"""Render a `brew style`-compliant Homebrew Cask (`Casks/diting.rb`) for `chenchaoyi/homebrew-tap`.

Usage:
    python3 scripts/render_homebrew_cask.py --version 3.0.0 --shasums-file dist/SHASUMS256.txt --output Casks/diting.rb
    python3 scripts/render_homebrew_cask.py --version v3.0.0 --sha256-arm64 <hex> --sha256-x86-64 <hex>
"""

from __future__ import annotations

import argparse
from pathlib import Path
import re
import sys

_VERSION_RE = re.compile(r"^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)(?:-[0-9A-Za-z.-]+)?$")
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")


def normalize_version(raw: str) -> str:
    clean = raw.strip()
    if clean.startswith("v"):
        clean = clean[1:]
    if not _VERSION_RE.match(clean):
        raise ValueError(f"invalid semantic version for Homebrew cask: {raw!r}")
    return clean


def parse_shasums(text: str, version: str) -> tuple[str, str]:
    arm_name = f"diting-{version}-darwin-arm64.tar.gz"
    intel_name = f"diting-{version}-darwin-x86_64.tar.gz"
    found: dict[str, str] = {}
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        parts = line.split()
        if len(parts) < 2:
            continue
        digest = parts[0].lower()
        filename = Path(parts[1].lstrip("*")).name
        if filename in (arm_name, intel_name):
            if not _SHA256_RE.match(digest):
                raise ValueError(f"malformed sha256 digest for {filename}: {parts[0]!r}")
            found[filename] = digest
    missing = [n for n in (arm_name, intel_name) if n not in found]
    if missing:
        raise ValueError(f"SHASUMS256.txt missing entries for: {', '.join(missing)}")
    return found[arm_name], found[intel_name]


def render_cask(
    *,
    version: str,
    sha256_arm64: str,
    sha256_x86_64: str,
    repo_slug: str = "chenchaoyi/diting",
) -> str:
    ver = normalize_version(version)
    arm = sha256_arm64.strip().lower()
    intel = sha256_x86_64.strip().lower()
    if not _SHA256_RE.match(arm):
        raise ValueError(f"invalid arm64 sha256: {sha256_arm64!r}")
    if not _SHA256_RE.match(intel):
        raise ValueError(f"invalid x86_64 sha256: {sha256_x86_64!r}")

    return f'''# typed: false
# frozen_string_literal: true

# Published by diting's release workflow. DO NOT EDIT.
cask "diting" do
  arch arm: "arm64", intel: "x86_64"

  version "{ver}"
  sha256 arm:   "{arm}",
         intel: "{intel}"

  url "https://github.com/{repo_slug}/releases/download/v#{{version}}/diting-#{{version}}-darwin-#{{arch}}.tar.gz"
  name "diting"
  desc "Real-time listening post and menu-bar sentinel for Wi-Fi, BLE, LAN, and RF"
  homepage "https://github.com/{repo_slug}"

  livecheck do
    skip "Auto-generated on release."
  end

  depends_on macos: :ventura

  app "diting-#{{version}}/share/diting.app"
  binary "diting-#{{version}}/libexec/diting/diting", target: "diting"

  postflight_steps do
    run "/usr/bin/xattr", args: ["-dr", "com.apple.quarantine", "{{{{staged_path}}}}/diting-#{{version}}/libexec/diting"]
    run "/usr/bin/xattr", args: ["-dr", "com.apple.quarantine", "{{{{appdir}}}}/diting.app"]
  end

  uninstall launchctl: [
              "dev.ccy.diting.daemon",
              "dev.ccy.diting.menubar",
            ],
            quit:      "dev.ccy.diting.desktop"

  zap trash: [
    "~/.config/diting",
    "~/.diting",
    "~/Library/Application Support/diting",
    "~/Library/LaunchAgents/dev.ccy.diting.daemon.plist",
    "~/Library/LaunchAgents/dev.ccy.diting.menubar.plist",
    "~/Library/Preferences/dev.ccy.diting.desktop.plist",
  ]
end
'''


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Render Homebrew Cask Casks/diting.rb.")
    parser.add_argument("--version", required=True, help="Release version (e.g. 3.0.0 or v3.0.0)")
    parser.add_argument("--shasums-file", type=Path, help="Path to SHASUMS256.txt")
    parser.add_argument("--sha256-arm64", help="Explicit SHA-256 for darwin-arm64 tarball")
    parser.add_argument("--sha256-x86-64", help="Explicit SHA-256 for darwin-x86_64 tarball")
    parser.add_argument("--repo", default="chenchaoyi/diting", help="GitHub owner/repo slug")
    parser.add_argument("--output", type=Path, help="Write output file atomically (stdout if omitted)")
    args = parser.parse_args(argv)

    try:
        ver = normalize_version(args.version)
        if args.shasums_file is not None:
            arm_sha, intel_sha = parse_shasums(
                args.shasums_file.read_text(encoding="utf-8"),
                ver,
            )
        elif args.sha256_arm64 and args.sha256_x86_64:
            arm_sha, intel_sha = args.sha256_arm64, args.sha256_x86_64
        else:
            raise ValueError("pass either --shasums-file or both --sha256-arm64 and --sha256-x86-64")
        rendered = render_cask(
            version=ver,
            sha256_arm64=arm_sha,
            sha256_x86_64=intel_sha,
            repo_slug=args.repo,
        )
    except (OSError, ValueError) as exc:
        print(f"render_homebrew_cask: error: {exc}", file=sys.stderr)
        return 1

    if args.output is not None:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        tmp = args.output.with_suffix(args.output.suffix + ".tmp")
        tmp.write_text(rendered, encoding="utf-8")
        tmp.replace(args.output)
    else:
        sys.stdout.write(rendered)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
