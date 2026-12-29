## ADDED Requirements

### Requirement: `diting scan` human output SHALL localize structured sensor errors while keeping `--json` English
When a sensor in `diting scan` fails with a structured error (such as missing Bluetooth permission, incompatible/missing helper, or unassociated LAN), human-readable output under `DITING_LANG=zh` SHALL render the error in Chinese, while `diting scan --json` SHALL preserve the stable English error string.

#### Scenario: ZH scan with ungranted Bluetooth permission
- **WHEN** the user runs `DITING_LANG=zh diting scan --ble` while Bluetooth authorization is `not_determined`
- **THEN** stdout displays the Chinese explanation mentioning `diting setup` rather than raw English `BLE unavailable (Bluetooth permission: not_determined)`
- **AND** `DITING_LANG=zh diting scan --ble --json` preserves the stable English `"error"` field
