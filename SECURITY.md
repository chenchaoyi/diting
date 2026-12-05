# Security

`diting` (`wifiscope`) is a **public, open-source** repository that also holds
the companion relay (`relay/`) and macOS helper (`helper/`). The rule is simple:

> **No secret value or personal wireless capture ever lives in the repo.**
> Secrets live in Cloudflare Worker encrypted secrets, GitHub Actions secrets,
> macOS Keychain, and git-ignored local runtime files. Committed config files
> (`relay/wrangler.jsonc`, `*.example.*`) hold only non-secret identifiers or
> placeholders.

## Where secrets & sensitive local files live

| Kind | Home | Rotation / handling |
|---|---|---|
| Cloudflare Worker APNs credentials (`APNS_KEY`, `APNS_KEY_ID`, `APNS_TEAM_ID`) | Worker encrypted secret store | `cd relay && npx wrangler secret put <NAME> && npm run deploy` |
| Desktop companion channel key (`key_b64`) & cursor | `~/.config/diting/diting-companion.json` + `.seq` (`0600` in `0700` dir; legacy `./diting-companion.json` fallback) | Run `diting companion unpair` + `diting companion pair` (rotates channel & key) |
| Personal AP inventory / scene pins / familiarity DB | `~/.config/diting/{aps.yaml,scenes.yaml,diting-familiarity.json}` (`0600` for store; legacy CWD fallback) | Never commit; edit `*.example.*` templates instead |
| Wireless captures & LLM exports | Local `diting-*.jsonl` (`0600`), `~/.diting/` (`0700`/`0600`), `diting-analysis-for-llm-*.md` (git-ignored) | Scrub with `--anonymize` (supported in `--for-llm`, `--json`, and plain stdout) before sharing |
| macOS Wi-Fi passwords (for `join` action) | macOS login Keychain (`.userPresence` ACL) | Managed by Keychain Access; helper passes password via `0600` temp file and deletes immediately |

Never put tokens or private keys in `relay/wrangler.jsonc` `"vars"` — that file
is committed in plaintext.

## Guards in place

- **`.gitignore`** blocks runtime secrets and captures (`diting-companion.json`,
  `diting-familiarity.json`, `aps.yaml`, `scenes.yaml`, `diting-*.jsonl`,
  `*.p8`, `*.p12`, `*.pem`, `.dev.vars`).
- **Pre-push hook (`.githooks/pre-push`)** blocks direct pushes to `main` and
  checks author/committer email identity before pushing to a public remote.
- **Blind relay contract**: the relay stores only ciphertext envelopes and
  hashes of derived bearer tokens (`sha256(HMAC(key, ...))`), enforces request
  body size caps (`413`), validates APNs hex device tokens, and prunes expired
  rows via Cron. Push notifications default to **opaque** content-free category
  doorbells (`DITING_COMPANION_PUSH_PRIVACY=opaque`); opt into cleartext
  summaries only explicitly via `DITING_COMPANION_PUSH_PRIVACY=summary`.
- **Active LAN probe guards**: UPnP `LOCATION` fetches enforce `http`/`https`
  only, literal RFC 1918 IPv4 pinned to the SSDP sender IP, no redirects or
  proxies, and reject XML `<!DOCTYPE`/`<!ENTITY` declarations; NBNS responses
  require matching source IP and transaction ID.

## If a secret ever lands in a commit

A secret pushed to a public repo should be treated as compromised immediately.
**Rotate first, purge history second:**

1. **Rotate the leaked secret immediately** (APNs `.p8` key, channel pairing,
   or GitHub token) — this is the actual containment step.
2. Then scrub git history (`git filter-repo`) and force-push. History rewrite
   alone is never a substitute for rotation.

## Reporting

Please report security issues privately via GitHub Security Advisories or by
emailing the maintainer rather than filing a public issue with exploit details.
