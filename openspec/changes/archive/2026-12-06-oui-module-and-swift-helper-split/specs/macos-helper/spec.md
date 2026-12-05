## MODIFIED Requirements

### Requirement: BLE advertisement objects SHALL plumb the `CBAdvertisementData` dict fields needed by downstream decoders
The helper SHALL emit, for each advertisement received from
CoreBluetooth's `centralManager(_:didDiscover:advertisementData:rssi:)`
callback, the following raw fields when CoreBluetooth provides them:

- `id` — peripheral UUID
- `rssi_dbm` — int (omitted when CoreBluetooth's 127 sentinel
  appears, or when the value is implausible >= 0 dBm)
- `is_connectable` — bool
- `name` — local name when present
- `service_uuids` — list of strings, when present
- `manufacturer_id` + `manufacturer_hex` — when manufacturer-specific
  data is present (>= 2 bytes)
- `service_data` — `{uuid: hex_string}`, when present (schema-4+)
- `tx_power_dbm` — int, when present (schema-4+)
- `solicited_service_uuids` — list of strings, when present (schema-4+)
- `overflow_service_uuids` — list of strings, when present (schema-4+)

The helper SHALL NOT duplicate protocol-level classification (`type` /
`device_class`) in Swift; Python's `diting.ble.detect_advertisement()`
owns canonical advertisement classification from the raw fields above
(while continuing to tolerate optional `type` / `device_class` fields
from older helper bundles).

Fields not present in the advertisement SHALL be omitted from the JSON
object, NOT emitted with null / empty-string sentinels.

#### Scenario: Advertisement with full fields
- **WHEN** an iPhone broadcasts a Nearby Info packet (cid 76, type 0x10)
- **THEN** the helper emits `id`, `rssi_dbm`, `is_connectable`, `manufacturer_id=76`, `manufacturer_hex`, and `tx_power_dbm` (when reported), omitting `type` and `device_class`, and Python's `ble.py` classifies `device_class="iPhone"` from `manufacturer_hex`

#### Scenario: Service-only beacon
- **WHEN** an Eddystone beacon broadcasts service-data on FEAA without a manufacturer-specific data field
- **THEN** the JSON object contains `service_uuids=["FEAA"]` and `service_data={"FEAA": "<hex>"}` and OMITS `manufacturer_id` / `manufacturer_hex`
