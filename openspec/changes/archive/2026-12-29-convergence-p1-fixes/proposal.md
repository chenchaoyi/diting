# Proposal: Clean-Room Convergence P1 Fixes

## Why
A clean-room audit of `v2.3.4..HEAD` identified six concrete P1 issues plus one detail-modal label spacing defect:
1. All four detail modals unconditionally reset scroll to `y=0` on every `sync_to_app_selection()` call, causing background 2 s BLE / LAN snapshots to yank the user's scroll position back to the top.
2. `bthome.py` had wrong byte lengths for `0x56` (conductivity: 4 instead of 2) and `0x5E` (direction: 1 instead of 2), corrupting multi-object BTHome v2 frames.
3. `mibeacon.py` decoded `0x1017` (uint32 idle seconds without motion) and `0x000F` (motion event with uint24 lux) via `bool(val[0])`, inverting idle time and returning `False` for motion at 0 lux.
4. `familiarity.py` docstring drifted from the locked precedence order (`static_sub` -> `manufacturer_hex` -> `service_data_id`).
5. `troubleshoot` emitted `network_changes` without an EN human label in `_HUMAN_CHECK_LABELS` or ZH catalog entry in `i18n.py`.
6. `BonjourPoller.events()` executed all `remove` items before all `add`/`update` items across a batch, allowing an `[update, remove]` pair for the same service key to resurrect the removed service.
7. `BLEDetailScreen._section_decoded()` used `pad_cells(leaf, 16)` with no separator space, abutting 16-char keys like `device_type_name` against their values.

## What Changes
- **Detail modal scroll preservation & scoped sync (`tui/detail_modals.py`, `tui/app.py`)**: Only reset `#*-detail-scroll` to `y=0` when the inspected item identity actually changes; scope background BLE/LAN modal syncs by modal class; add guaranteed spacing in `BLEDetailScreen._section_decoded()`.
- **Decoder correctness (`decoders/bthome.py`, `decoders/mibeacon.py`)**: Fix BTHome v2 `0x56`/`0x5E` lengths to `2`; decode MiBeacon `0x1017` as `no_motion_s` + `motion=(idle==0)` and `0x000F` as `motion=True` + `illuminance_lux`.
- **Bonjour causal batch ordering (`mdns.py`)**: Group batch callbacks per `(type_, name)` so operations on different services run concurrently while operations on the same service run strictly in queue order (never resurrecting a removed service).
- **Troubleshoot label & familiarity docstring (`cli/troubleshoot_cmd.py`, `i18n.py`, `familiarity.py`)**: Add `network_changes` to `_HUMAN_CHECK_LABELS` and `i18n.py`, and align `familiarity_key()` docstring with the locked precedence ladder.
