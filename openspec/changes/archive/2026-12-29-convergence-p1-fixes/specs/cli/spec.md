## ADDED Requirements

### Requirement: Troubleshoot human output SHALL localize the network_changes check label in EN and ZH
`_HUMAN_CHECK_LABELS` in `src/diting/cli/troubleshoot_cmd.py` and the ZH catalog in `src/diting/i18n.py` SHALL provide human-readable labels for `"network_changes"` (`Network changes` / `网络切换`).

#### Scenario: Troubleshoot renders localized network_changes check label
- **WHEN** `troubleshoot` renders a report containing a `network_changes` check in EN or ZH
- **THEN** the label prints `Network changes` in EN and `网络切换` in ZH rather than raw `network_changes`
