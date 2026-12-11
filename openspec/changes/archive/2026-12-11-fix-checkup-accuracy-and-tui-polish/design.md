# Design
- `camera_checkup.py`: `_is_apple_find_my_separated()` + `_has_google_fmdn_service_data()` + `_NON_TRACKER_APPLE_TOKENS`.
- `gateway_audit.py`: `classify_nxdomain_probe(ips_a, ips_b)` returning `(hijacked, fake_ip_proxy, ips)`, plus additive `dns_fake_ip_proxy` field on `GatewayAuditReport`.
- `tui/app.py`: distinct warm-up copy in `update_environment_ble()` and peer-host vendor map in `BonjourPanel`.
