## ADDED Requirements

### Requirement: WAN history reset SHALL be safe during concurrent aggregation
When `LatencyPoller._resolve_and_update_wan()` detects a WAN target IP change on a daemon worker thread, it SHALL replace `self._history["wan"]` with a fresh `deque()` rather than mutating the existing `deque` in place, preventing `RuntimeError: deque mutated during iteration` during concurrent `aggregate("wan")` reads.

#### Scenario: Concurrent aggregate during WAN IP transition does not raise
- **WHEN** `aggregate("wan")` iterates the prior history deque while `_resolve_and_update_wan()` swaps to a new WAN IP
- **THEN** the prior deque is untouched and `self._history["wan"]` points to a fresh empty deque
