# familiarity-store Specification Delta

## ADDED Requirements

### Requirement: FamiliarityStore SHALL persist user aliases and tri-state trust classifications
`FamiliarityStore` SHALL support persisting an optional user `alias` and a
tri-state `trust_state` (`confirmed` / `unconfirmed` / `suspicious`) per stable
entity key while remaining backward-compatible with legacy `trusted: true`
records. Entities with an alias or explicit `trust_state` SHALL be pinned
against retention pruning, and `build_lan_snapshot_payload` SHALL attach saved
`alias` and `trust_state` metadata to matching LAN hosts.

#### Scenario: Setting an alias and suspicious state survives reload and pruning
- **WHEN** `set_alias("lan:aa:bb:cc:dd:ee:01", "Living Room TV")` and `set_trust_state("lan:aa:bb:cc:dd:ee:01", "suspicious")` are flushed and reloaded
- **THEN** `alias_for` returns `"Living Room TV"`, `trust_state_for` returns `"suspicious"`, and `_prune` preserves the record
