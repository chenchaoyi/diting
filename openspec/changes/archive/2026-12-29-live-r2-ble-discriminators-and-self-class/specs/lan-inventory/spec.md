## ADDED Requirements

### Requirement: LANInventoryPoller SHALL classify the local Mac self host via hw.model when Bonjour is unavailable
On macOS, when Bonjour has not supplied a model identifier for the local host (`is_self=True`), `LANInventoryPoller` SHALL fall back to a cached `sysctl -n hw.model` lookup so `this Mac` receives its `laptop` or `desktop` device class even on networks without mDNS.

#### Scenario: Corporate network without mDNS still classifies this Mac
- **WHEN** `LANInventoryPoller` builds the `self` host on macOS without Bonjour records
- **THEN** `self` host carries `bonjour_model` from `hw.model` and resolves `device_class` (`laptop` or `desktop`)
