## ADDED Requirements

### Requirement: Sealed `companion.hello` command SHALL convey paired mobile peer identity end-to-end encrypted
The `command` control vocabulary SHALL include `companion.hello`, sealed under the channel's XSalsa20-Poly1305 symmetric key on the ephemeral command route so the blind relay never observes plaintext device metadata. Upon opening a valid `companion.hello` command (or `_client` metadata attached to a control command), the desktop SHALL persist bounded peer identity fields (`peer_id`, `device_name`, `device_model`, `platform`, `os_version`, `app_version`, `first_seen`, `last_seen`) in a channel-scoped `0600` peer registry cleared on unpair or key rotation, and reply with a `command_ack` event.

#### Scenario: Mobile peer handshake updates desktop peer registry without leaking plaintext to relay
- **WHEN** a paired mobile app sends a sealed `companion.hello` command carrying `peer_id`, `device_model="iPhone 16 Pro"`, and `app_version="0.9.3+35"`
- **THEN** the desktop decrypts the command, records the peer in `diting-companion.peers.json` (`0600`), emits `command_ack(cmd="companion.hello", ok=true)`, and the relay sees only opaque ciphertext
