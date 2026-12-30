# Security

`diting` (`wifiscope`) is a **public, open-source** repository that also holds
the blind companion relay (`relay/`) and unified macOS Menu Bar & TCC bundle
(`helper/` → `diting.app`). The rule is simple:

> **No secret value or personal wireless capture ever lives in the repo.**
> Secrets live in Cloudflare Worker encrypted secrets, GitHub Actions repository
> secrets, macOS Keychain, and git-ignored `0600` local runtime files. Committed
> config files (`relay/wrangler.jsonc`, `*.example.*`) hold only non-secret
> identifiers or placeholders.

## Where secrets & sensitive local files live

| Kind | Home | Rotation / handling |
|---|---|---|
| Cloudflare Worker APNs credentials (`APNS_KEY`, `APNS_KEY_ID`, `APNS_TEAM_ID`) | Cloudflare Worker encrypted secret store | `cd relay && npx wrangler secret put <NAME> && npm run deploy` |
| GitHub Actions release signing, notarization & Tap secrets (`MACOS_CERT_P12`, `MACOS_CERT_PASSWORD`, `MACOS_NOTARY_KEY_P8`, `MACOS_NOTARY_KEY_ID`, `MACOS_NOTARY_ISSUER`, `HOMEBREW_TAP_TOKEN`) | GitHub Actions encrypted repository secrets (`chenchaoyi/diting`) | Revoke in Apple Developer / App Store Connect / GitHub PAT settings first, then rotate via `gh secret set <NAME> < file` |
| Desktop companion channel key (`key_b64`) & cursor | `~/.config/diting/diting-companion.json` + `.seq` (`0600` in `0700` dir; legacy `./diting-companion.json` fallback) | Run `diting companion unpair` + `diting companion pair` (writes `410 Gone` tombstone on relay and rotates key) |
| Personal AP inventory / scene pins / familiarity DB | `~/.config/diting/{aps.yaml,scenes.yaml,diting-familiarity.json}` (`0600` for store; legacy CWD fallback) | Never commit; edit `*.example.*` templates instead |
| Daemon runtime snapshots, outage ledger & wireless captures | `~/.diting/` (`0700` dir, `0600` `daemon-status.json` & `outages.jsonl`), local `diting-*.jsonl` (`0600`), `diting-analysis-for-llm-*.md` (git-ignored) | Scrub with `--anonymize` (supported in `--for-llm`, `--json`, and plain stdout) before sharing |
| macOS Wi-Fi passwords (for `join` action) | macOS login Keychain (`.userPresence` Touch ID / password ACL) | Managed by Keychain Access; `diting.app` passes credentials via `0600` temp handoff file and unlinks immediately |

Never put tokens or private keys in `relay/wrangler.jsonc` `"vars"` — that file
is committed in plaintext.

## Guards in place

- **`.gitignore`** blocks runtime secrets, certificates, and captures (`diting-companion.json`,
  `diting-familiarity.json`, `aps.yaml`, `scenes.yaml`, `diting-*.jsonl`,
  `*.p8`, `*.p12`, `*.pem`, `.dev.vars`).
- **Pre-push hook (`.githooks/pre-push`)** blocks direct pushes to `main` and
  checks author/committer email identity before pushing to a public remote.
- **Zero-knowledge blind relay (`https://diting-relay.ccy.dev`)**: stores only
  libsodium `secretbox` ciphertext envelopes and `sha256` hashes of derived
  HMAC bearer tokens, enforces request body caps (`413`), records `410 Gone`
  tombstones on `unpair`, validates APNs hex tokens, and prunes expired rows
  hourly. Push notifications default to **`opaque`** content-free category
  doorbells (`DITING_COMPANION_PUSH_PRIVACY=opaque`), decrypted locally on the
  phone inside the Notification Service Extension; cleartext one-line push
  summaries require explicit `DITING_COMPANION_PUSH_PRIVACY=summary`.
- **Active LAN & remote-command SSRF/XXE guards**: UPnP `LOCATION` fetches
  enforce `http`/`https` only, literal RFC 1918 IPv4 pinned to the SSDP sender
  IP, zero redirects/proxies, and reject XML `<!DOCTYPE`/`<!ENTITY`
  declarations; NBNS responses require matching source IP and transaction ID;
  remote `lan.port_scan` is restricted strictly to the desktop's active private
  LAN subnet, and `lan.wol` enforces strict unicast 6-byte MAC validation.

## If a secret ever lands in a commit

A secret pushed to a public repo must be treated as compromised immediately.
**Rotate first, purge history second:**

1. **Revoke and rotate the leaked credential immediately** (Apple certificate /
   App Store Connect `.p8` / APNs key / companion channel / GitHub PAT) — this
   is the actual containment step.
2. Then scrub git history (`git filter-repo`) and force-push if appropriate.
   History rewrite alone is never a substitute for rotation.

## Reporting

Report security vulnerabilities privately via GitHub Security Advisories on
`chenchaoyi/diting` or by emailing the maintainer rather than filing a public
issue with exploit details.
