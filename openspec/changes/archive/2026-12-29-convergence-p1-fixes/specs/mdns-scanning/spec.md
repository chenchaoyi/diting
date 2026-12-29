## ADDED Requirements

### Requirement: BonjourPoller batch resolution SHALL preserve per-service causal callback ordering
When draining queued callbacks in `BonjourPoller.events()`, callbacks for distinct `(type_, name)` keys MAY execute concurrently under the semaphore, while callbacks targeting the same `(type_, name)` SHALL execute strictly in FIFO queue order so an `[update, remove]` or `[add, remove]` sequence cannot resurrect a removed service.

#### Scenario: Update followed by remove in the same tick removes the service cleanly
- **WHEN** `[("update", type_, name), ("remove", type_, name)]` arrive in the same `BonjourPoller` batch
- **THEN** the `remove` executes after the `update` and the service does not remain in `_state`
