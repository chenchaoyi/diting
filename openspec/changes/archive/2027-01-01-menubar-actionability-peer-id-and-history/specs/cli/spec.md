## ADDED Requirements

### Requirement: `devices` and `history` SHALL be dispatchable canonical CLI verbs alongside consistent `outages` and peer-aware `companion status`
The CLI SHALL expose `diting devices` (`list`, `trust`, `flag`, `reset`, `trust-active` with `--unconfirmed`, `--active`, `--alias`, `--json`) to inspect and update `FamiliarityStore` device trust states, and `diting history` (`--since`, `--category`, `--search`, `--limit`, `--markdown`, `--json`) to query unified outage and daemon event history. `diting outages` SHALL apply the same isolated router CoPP/unrouted-commute artifact filter as `diting report` by default (exposing `--raw` for unfiltered records), and `diting companion status [--json]` SHALL report decrypted paired mobile peer metadata (`peers`, `awaiting_peer`) when paired.

#### Scenario: Confirming an unconfirmed LAN device via CLI
- **WHEN** the user runs `diting devices trust aa:bb:cc:dd:ee:ff --alias "Living Room TV" --json`
- **THEN** `FamiliarityStore` persists `trust_state="confirmed"` and `alias="Living Room TV"` for `lan:aa:bb:cc:dd:ee:ff`, stdout prints a JSON confirmation object, and the process exits 0

#### Scenario: Querying unified historical activity by category
- **WHEN** the user runs `diting history --since 7d --category outages --json`
- **THEN** stdout emits a structured JSON object containing chronological outage history entries matching `diting outages --days 7`, and exits 0
