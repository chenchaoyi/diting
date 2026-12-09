# Design: Precision APNs Critical Priority

1. **`src/diting/companion/relay_client.py`**:
   - Add `critical: bool = False` keyword parameter to `enqueue(...)` and track critical envelope object IDs alongside `_silent_ids` (dropping on eviction/flush).
   - Emit `"critical": True` inside the stripped `push` sibling when `critical` is True and not `silent`.
2. **`src/diting/companion/sink.py`**:
   - Compute `critical = (not silent and payload.get("type") == "insight" and payload.get("severity") == "critical")` in `_enqueue_payload()` and pass `critical=critical` to `self._client.enqueue(...)`.
3. **`relay/src/apns.js`**:
   - Change `const timeSensitive = Boolean(opts.critical);` so only explicitly critical threats receive `interruption-level: "time-sensitive"`.
