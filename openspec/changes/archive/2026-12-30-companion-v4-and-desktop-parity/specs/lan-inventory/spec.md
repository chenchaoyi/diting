# lan-inventory Specification Delta

## ADDED Requirements

### Requirement: LANDetailScreen SHALL provide inline Quick Ping, Port Scan, Wake-on-LAN, and Trust actions
`LANDetailScreen` SHALL display saved alias and trust state when available and
SHALL expose interactive actions for Quick Ping (`p`), subnet-gated Common Port
Scan (`s`), unicast-validated Wake-on-LAN (`w`), and Trust-state cycling (`t`)
using the shared `lan_actions` module and `FamiliarityStore`.

#### Scenario: Cycling trust state in LANDetailScreen persists to FamiliarityStore
- **WHEN** the user presses `t` in `LANDetailScreen` on a host with MAC `aa:bb:cc:dd:ee:01`
- **THEN** the host's trust state advances (`unconfirmed -> confirmed -> suspicious -> unconfirmed`) and persists to `FamiliarityStore`
