## ADDED Requirements

### Requirement: BLEDetailScreen SHALL omit empty Manufacturer data sections for GATT-service-only devices
When a `BLEDevice` has neither `vendor_id` nor `manufacturer_hex`, `BLEDetailScreen` SHALL omit the `Manufacturer data` section if `services` or `service_data` is already populated.

#### Scenario: GATT-service-only wearable detail omits empty Manufacturer data heading
- **WHEN** `BLEDetailScreen` renders a device identified via GATT service UUIDs with `vendor_id=None` and `manufacturer_hex=None`
- **THEN** the modal omits the `Manufacturer data` section instead of rendering `(no manufacturer-specific data)`
