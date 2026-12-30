"""Protocol version + back-compat tolerance.

The version is a single integer major. The rule mirrors the macOS-helper
schema rule: a newer producer adds fields additively within a major and
never changes the meaning of an existing field, so a consumer that knows
major N tolerates any payload stamped N. A payload stamped with an
unknown (newer) major is refused — abstained on — rather than processed.
"""

from __future__ import annotations

PROTOCOL_VERSION = 4

# The set of protocol majors this build can decode. A build that
# understands the v2 vocabulary (the `insight` event) still decodes every
# v1 envelope; v3 adds the non-event `command` / `media` message classes
# (remote camera); v4 adds silent desktop telemetry (`desktop_status`,
# `checkup_result`, `command_ack`) and bounded remote control commands,
# so this build lists {1, 2, 3, 4}.
SUPPORTED_VERSIONS: frozenset[int] = frozenset({1, 2, 3, 4})

# The `command` / `media` sealed message classes (remote camera) were
# introduced at v3 and are NOT events. They stamp their envelopes at this
# minimum-decodable major — the same policy EVENT_MIN_VERSION applies to
# events — so a v1/v2-only phone abstains on them without being blinded to
# ordinary event traffic.
MESSAGE_MIN_VERSION = 3

# Per-event minimum envelope version: the lowest protocol major that can
# decode an event of this type. Every type defined at v1 is omitted
# (default 1); `insight` was introduced at v2; v4 silent telemetry / ack
# payloads stamp v4 so v1-v3 peers keep receiving all existing events and
# abstain only on v4-only silent events.
EVENT_MIN_VERSION: dict[str, int] = {
    "insight": 2,
    "desktop_status": 4,
    "checkup_result": 4,
    "command_ack": 4,
}


def envelope_version_for(event_type: object) -> int:
    """The minimum protocol major needed to decode ``event_type``.

    Unknown / non-str types fall back to ``1`` — a v1 envelope is the most
    broadly decodable; an unknown type is a producer bug we do not want to
    hide behind a higher version.
    """
    if isinstance(event_type, str):
        return EVENT_MIN_VERSION.get(event_type, 1)
    return 1


def is_supported_version(version: object) -> bool:
    """True iff ``version`` is a protocol major this build can decode.

    Non-int input (a malformed or absent field) is unsupported, never a
    crash — callers abstain on False.
    """
    return isinstance(version, int) and not isinstance(version, bool) and (
        version in SUPPORTED_VERSIONS
    )
