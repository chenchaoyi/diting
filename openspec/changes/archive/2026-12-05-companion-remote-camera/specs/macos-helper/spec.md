## ADDED Requirements

### Requirement: The helper SHALL expose a `camsnap` subcommand that captures one JPEG frame
The helper bundle SHALL expose a `camsnap` subcommand that opens the default
video capture device, grabs a single still frame, encodes it as JPEG, and prints
a schema-versioned JSON object to stdout carrying the format, pixel width and
height, and the base64 image bytes. It SHALL accept optional parameters for
target dimensions and JPEG quality. On camera TCC denial it SHALL fail fast with
the helper's denial exit code (3), never emitting a partial or fake frame. The
subcommand SHALL live on the existing `diting-tianer` bundle so it inherits that
bundle's cdhash and single TCC subject, rather than shipping a second bundle.

#### Scenario: One-shot frame to stdout
- **WHEN** `camsnap` is invoked and camera access is authorized
- **THEN** it prints one JSON object with `schema`, `fmt`, width, height, and base64 JPEG bytes, then exits 0

#### Scenario: Camera denied fails loud
- **WHEN** `camsnap` is invoked and camera access is denied or restricted
- **THEN** it exits with code 3 and emits no image bytes

#### Scenario: camsnap response carries its own schema integer
- **WHEN** the `camsnap` JSON output is parsed
- **THEN** it carries a `schema` integer independent of the `wifi-scan` and `associate` schemas, versioned additively

### Requirement: The helper SHALL expose a `camstream` subcommand for warmed-up continuous frames
The helper bundle SHALL expose a `camstream` subcommand that opens the default video capture device once, warms up auto-exposure, and emits newline-delimited schema-versioned JPEG JSON frames to stdout until terminated, avoiding per-frame cold-start latency and underexposed first frames.

#### Scenario: Continuous warmed-up stream to stdout
- **WHEN** `camstream` is invoked and camera access is authorized
- **THEN** it opens the camera once, warms up auto-exposure, emits newline-delimited JPEG JSON frames carrying `schema`, `fmt`, width, height, and base64 JPEG bytes, and exits cleanly on termination

#### Scenario: Bundle declares camera usage description
- **WHEN** the helper bundle is built with `NSCameraUsageDescription` in `Info.plist`
- **THEN** macOS can prompt for Camera TCC access during foreground `diting companion camera on` or TUI camera enablement, and any prior bundle cdhash invalidation is recovered via `diting setup`
