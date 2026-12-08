## ADDED Requirements

### Requirement: BLE scan JSON completeness and ephemeral-token familiarity hygiene
`_ble_device_to_dict()` SHALL include `device_class`, `familiarity_key("ble", ...)` SHALL ignore ephemeral rotating Base64 token names, and BLE heuristics SHALL recognize common office accessory brands (`SIBYL`, `Wuqi`) and named device classes (`Keyboard`, `Trackpad`, `Fitness Band`, `Printer`).

#### Scenario: Rotating Base64 app token does not create a disposable familiarity key
- **WHEN** `familiarity_key("ble", vendor_id=0x004C, name="NGNSCTGi1VWQot0QpKQUXGV20")` is evaluated
- **THEN** it returns `None` instead of keying on the rotating token string
