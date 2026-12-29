## ADDED Requirements

### Requirement: Bonjour by-host grouping SHALL fold hostnames case-insensitively and localize detail labels
`_bonjour_group_hosts()` SHALL group hostnames case-insensitively so mixed-case announcements for the same `.local` host collapse into one row with ellipsis-truncated names. `BonjourDetailScreen` SHALL route `via {trace}` and decoded TXT field labels (`model`, `macOS`, `firmware`, `device MAC`) through `t()`.

#### Scenario: Mixed-case Bonjour host announcements collapse into one row
- **WHEN** two services announce `MyMac.local.` and `mymac.local.`
- **THEN** `_bonjour_group_hosts()` returns a single host group containing both services
