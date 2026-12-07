## ADDED Requirements

### Requirement: Complete ZH localization for checkup, setup, filter tokens, and Rich Text
The Chinese catalog SHALL translate the `link` events filter token, `Confirm` consent binding, `setup` permission labels, and all structured LAN camera finding reasons and unavailable notes in `diting checkup`, and Rich `Text` translations SHALL not embed literal Markdown `**` markers.

#### Scenario: Checkup LAN camera finding in ZH locale
- **WHEN** `diting --lang zh checkup` renders a LAN host with ONVIF, vendor OUI, UPnP, hostname/Bonjour, and open-port reasons
- **THEN** every reason line is rendered in Chinese while `--json` preserves stable English reason strings
