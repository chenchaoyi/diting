# Delta for ble-detail-modal

## ADDED Requirements

### Requirement: Calibrated 1 m reference for BLE distance estimation and live detail refresh
`BLEDetailScreen` SHALL estimate distance using `ibeacon.tx_power` (RSSI at 1 m) when present, and SHALL convert BLE AD Type `0x0A` antenna Tx Power (`d.tx_power_dbm >= -20`) to a 1 m reference by subtracting 41 dB (`d.tx_power_dbm - 41`) before calling `_free_space_distance_m()`. While open, `BLEDetailScreen` SHALL refresh when live BLE snapshots arrive, SHALL suppress the empty `Manufacturer data` placeholder on service-data-only rows, and `BLEHistory.record()` SHALL ignore duplicate consecutive timestamps.

#### Scenario: iPhone AD 0x0A Tx Power +8 dBm at RSSI -52 dBm yields realistic meter estimate
- **WHEN** `BLEDetailScreen` renders a device with `tx_power_dbm=8` and `rssi_dbm=-52`
- **THEN** distance is estimated using `-33 dBm` at 1 m (~8.9 m) rather than treating `+8 dBm` as 1 m RSSI (~1000 m)

#### Scenario: BLEHistory ignores duplicate stale timestamps
- **WHEN** `BLEHistory.record("dev1", t0, -60)` is called twice with the same timestamp `t0`
- **THEN** `BLEHistory.get("dev1")` contains exactly 1 sample
