## ADDED Requirements

### Requirement: FamiliarityStore SHALL persist user trust and mute state backward-compatibly
`FamiliarityStore` SHALL support `mark_trusted(key)`, `is_trusted(key)`, `mute(key_or_code, duration_s)`, and `is_muted(key_or_code)`, persisting optional `trusted` and `muted_until` fields in `diting-familiarity.json` while reading legacy files without those keys cleanly. Trusted entities SHALL classify as `habitual`.

#### Scenario: Trusted device persists across store reload
- **WHEN** `store.mark_trusted("lan:aa:bb:cc:dd:ee:ff")` is called and flushed, then reloaded into a new `FamiliarityStore`
- **THEN** `is_trusted("lan:aa:bb:cc:dd:ee:ff")` is `True` and `observe_seen()` classifies it as `habitual`
