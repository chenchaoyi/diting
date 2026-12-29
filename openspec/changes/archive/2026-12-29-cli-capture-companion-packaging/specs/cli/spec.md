## ADDED Requirements

### Requirement: `stream` flag validation SHALL precede scene resolution and startup banners SHALL localize cleanly
`diting stream --help` and invalid `diting stream` options SHALL short-circuit before `_resolve_scene_and_lan()` so no CoreWLAN/ARP probes run and no scene banner is printed to stderr. Startup scene banner reasons (`classify_environment()`), `gateway MAC {mac}` match labels, and `DITING_LAN_PROBE` `on`/`off` fallback labels SHALL route through `i18n.t()` with EN/ZH parity.

#### Scenario: stream --help does not probe Wi-Fi or print a scene banner
- **WHEN** the user runs `diting stream --help` or `diting stream --unknown`
- **THEN** `_resolve_scene_and_lan()` is not invoked and no scene banner is emitted to stderr

#### Scenario: Startup scene reasons localize in ZH
- **WHEN** `DITING_LANG=zh` is active and `classify_environment()` runs
- **THEN** the returned reason string is translated into Chinese
