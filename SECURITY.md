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
| Desktop companion channel key (`key_b64`) | Local `diting-companion.json` (git-ignored, `0600`) | Run `diting companion unpair` + `diting companion pair` (rotates channel & key) |
| Personal AP inventory / scene pins / familiarity DB | Local `aps.yaml`, `scenes.yaml`, `diting-familiarity.json` (git-ignored) | Never commit; edit `*.example.*` templates instead |
| Wireless captures & LLM exports | Local `diting-*.jsonl`, `diting-analysis-for-llm-*.md`, `/tmp/` (git-ignored) | Scrub with `--anonymize` before sharing with third-party LLMs |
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
  hashes of derived bearer tokens (`sha256(HMAC(key, ...))`).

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
