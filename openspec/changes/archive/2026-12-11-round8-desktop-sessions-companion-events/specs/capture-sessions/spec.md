## ADDED Requirements

### Requirement: Session Name Path-Traversal Guard
`SessionStore` SHALL validate session names (rejecting empty names, `.`, `..`, relative segments, and absolute paths) before reading, writing, or deleting session JSON files.

#### Scenario: Path-traversal session name passed to read or delete
- **WHEN** `read_record("../secret")` or `delete_record("/tmp/secret")` is called
- **THEN** `read_record` returns `None`, `delete_record` returns `False`, and files outside `sessions_dir` are never read or deleted
