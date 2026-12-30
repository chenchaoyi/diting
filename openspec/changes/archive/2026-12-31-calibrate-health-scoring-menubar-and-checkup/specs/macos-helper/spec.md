## ADDED Requirements

### Requirement: Menu Bar SHALL execute CLI tasks concurrently with dual-pipe draining, cancelable Checkup, and flock liveness
`MenuBarController` SHALL execute `diting` CLI commands on a concurrent background queue while draining `stdout` and `stderr` pipes concurrently via `DispatchGroup` under a bounded watchdog timeout (`35s` default), allow cancelling an in-progress inline Checkup (`Cancel` / `xmark`) by terminating the subprocess and restoring `.transient` popover behavior, verify daemon liveness via non-blocking `flock(LOCK_EX | LOCK_NB)` on `daemon.flock` (falling back to `kill(pid, 0)` only when `daemon.flock` is absent), and create watched state/config directories with `0o700` permissions.

#### Scenario: Cancelling an in-progress inline Checkup
- **WHEN** an inline Checkup subprocess is running and the operator clicks `Cancel` or `xmark`
- **THEN** `MenuBarController` terminates the active Checkup subprocess, clears `checkupRunning`, and restores `popover.behavior = .transient`

#### Scenario: Orphaned daemon.lock with recycled PID does not report running
- **WHEN** `daemon.lock` contains a live non-daemon PID while `daemon.flock` exists on disk and is unlocked
- **THEN** `readLiveMenuSnapshot` probes `daemon.flock`, detects that no process holds the exclusive lock, and reports `daemonRunning == false`

### Requirement: Menu Bar popover SHALL render honest pre-history state, lingering newcomers, localized checkup reasons, and bounded scroll findings
When `MenuSnapshot.weekly` is `nil`, `MenuBarPopoverView` SHALL render calm parenthesised italic empty-state copy rather than a fabricated `100/100 [A]` score. When `weekly.topUnconfirmed` is non-empty, the 7-day section SHALL preview the top 1–2 lingering unconfirmed devices. The header status capsule dot SHALL share `dotStateForSnapshot` state colors, structured English `diting checkup --json` finding reasons and CLI error fallbacks SHALL localize into Chinese when `zh == true`, and the checkup findings list SHALL cap its vertical height inside a `220 pt` `ScrollView` so small displays never clip the footer.

#### Scenario: Popover renders with nil weekly history and multi-finding Chinese checkup
- **WHEN** `MenuBarPopoverView` renders in Chinese with `snapshot.weekly == nil` and 15 checkup findings
- **THEN** the 7-day section shows parenthesised italic empty copy without `100/100`, finding reasons render in Chinese, and the findings container caps height via `ScrollView` keeping the footer visible
