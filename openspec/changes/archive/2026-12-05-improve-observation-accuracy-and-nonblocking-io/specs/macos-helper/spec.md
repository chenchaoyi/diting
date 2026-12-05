## ADDED Requirements

### Requirement: Helper launches SHALL isolate instances with `open -n`, pin ARC roots, report strongest security, and decode Eddystone-EID `0x30`
`diting-tianer` SHALL pass `-n` to `/usr/bin/open` in both `scan` and `notify` launch wrappers so concurrent invocations do not collide with an existing bundle instance, retain long-lived `BLEScanner` / `AVCaptureSession` / `CamStreamer` instances in file-scoped roots before `dispatchMain()`, evaluate `sampleSecurity` from strongest cipher (`wpa3Enterprise`/`wpa3Personal`) to weakest (`none`) so WPA2/WPA3 transitional APs report WPA3, and recognize Eddystone-EID via frame byte `0x30`.

#### Scenario: Transitional WPA2/WPA3 network reports WPA3
- **WHEN** `sampleSecurity` inspects a `CWNetwork` supporting both `wpa2Personal` and `wpa3Personal`
- **THEN** it returns `wpa3Personal` rather than `wpa2Personal`
