## ADDED Requirements

### Requirement: BTHome v2 0x56/0x5E and MiBeacon 0x1017/0x000F SHALL decode with spec-accurate field widths and semantics
BTHome v2 object `0x56` (conductivity) and `0x5E` (direction) SHALL consume 2 bytes (`uint16`). MiBeacon `0x1017` (`uint32` idle seconds without motion) SHALL decode `mibeacon.no_motion_s` and `mibeacon.motion = (idle_s == 0)`. MiBeacon `0x000F` (motion with `uint24` lux) SHALL decode `mibeacon.motion = True` and `mibeacon.illuminance_lux`.

#### Scenario: BTHome direction + battery and MiBeacon dark-room motion decode accurately
- **WHEN** decoding BTHome `405e50460164` or MiBeacon `0x000F` at 0 lux / `0x1017` at 120 s idle
- **THEN** BTHome returns `direction_deg=180.0` and `battery_pct=100`; MiBeacon `0x000F` returns `motion=True, illuminance_lux=0` and `0x1017` returns `no_motion_s=120, motion=False`
