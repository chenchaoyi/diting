## ADDED Requirements

### Requirement: EventsScreen SHALL render NetworkChangeEvent, filter Insights via key 8, show an inline key legend, and persist filter state
`_event_format_line()` SHALL format `NetworkChangeEvent` visibly (`[NET]`). `EventsScreen` SHALL bind key `8` to filter `InsightEvent` rows (`insights`), display an explicit category key legend in its footer, and persist its selected filter on `DitingApp._events_filter` across modal close/reopen.

#### Scenario: User filters insights and reopens Events modal
- **WHEN** the user presses `8` in `EventsScreen`, closes with `Esc`, and reopens with `m`
- **THEN** the `insights` filter remains active and shows `InsightEvent` rows while `NetworkChangeEvent` renders visibly under `all` and `link`
