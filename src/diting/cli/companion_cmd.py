"""Companion pairing and remote camera CLI subcommand (``diting companion``)."""

from __future__ import annotations

import json
import os
import sys

from ..i18n import t
from .registry import _emit_cli_error, _render_help

def _run_companion(argv: list[str]) -> None:
    """`diting companion {pair|status|unpair}` — manage mobile pairing.

    Companion modules are imported lazily so the crypto/QR dependencies
    do not load on the hot TUI / stream path."""
    if "-h" in argv or "--help" in argv:
        print(_render_help("companion"), end="")
        return
    if not argv or argv[0] == "--json":
        action = "status"
        rest = list(argv)
    else:
        action = argv[0]
        rest = argv[1:]
    if action == "pair":
        _companion_pair(rest)
    elif action == "status":
        json_mode = "--json" in rest
        unknown = [a for a in rest if a != "--json"]
        if unknown:
            _emit_cli_error(
                t("companion: unknown option {opt!r}", opt=unknown[0]),
                json_mode=json_mode,
                code=2,
            )
            sys.exit(2)
        _companion_status(json_mode=json_mode)
    elif action == "unpair":
        json_mode = "--json" in rest
        unknown = [a for a in rest if a != "--json"]
        if unknown:
            _emit_cli_error(
                t("companion: unknown option {opt!r}", opt=unknown[0]),
                json_mode=json_mode,
                code=2,
            )
            sys.exit(2)
        _companion_unpair(json_mode=json_mode)
    elif action == "camera":
        _companion_camera(rest)
    else:
        _emit_cli_error(
            t("companion: unknown action {action!r} (use pair / status / unpair / camera)",
              action=action),
            json_mode="--json" in rest,
            code=2,
        )
        sys.exit(2)


def _companion_relay_url(argv: list[str], *, json_mode: bool = False) -> str:
    relay: str | None = None
    i = 0
    while i < len(argv):
        a = argv[i]
        if a == "--relay":
            if i + 1 >= len(argv) or not argv[i + 1].strip():
                _emit_cli_error(
                    t("companion pair: --relay requires a URL"),
                    json_mode=json_mode,
                    code=2,
                )
                sys.exit(2)
            relay = argv[i + 1].strip()
            i += 2
        elif a.startswith("--relay="):
            val = a.split("=", 1)[1].strip()
            if not val:
                _emit_cli_error(
                    t("companion pair: --relay requires a URL"),
                    json_mode=json_mode,
                    code=2,
                )
                sys.exit(2)
            relay = val
            i += 1
        else:
            _emit_cli_error(
                t("companion: unknown option {opt!r}", opt=a),
                json_mode=json_mode,
                code=2,
            )
            sys.exit(2)
    if relay is not None:
        return relay
    env = os.environ.get("DITING_COMPANION_RELAY")
    if env:
        return env
    from .. import companion
    return companion.DEFAULT_RELAY_URL


def _load_existing_state_best_effort(cstate):
    """Load existing companion state, tolerating corrupt JSON so ``pair`` and
    ``unpair`` can always recover instead of crashing."""
    try:
        return cstate.load_state()
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        print(
            t("warning: ignoring corrupt companion state ({err})", err=str(exc)),
            file=sys.stderr,
        )
        return None


def _companion_pair(argv: list[str]) -> None:
    from ..companion import runtime as cruntime
    from ..companion import state as cstate
    from ..companion.protocol.errors import ProtocolError

    json_mode = "--json" in argv
    clean_argv = [a for a in argv if a != "--json"]
    relay = _companion_relay_url(clean_argv, json_mode=json_mode)
    # Generate & validate the new pairing BEFORE deleting any live remote
    # channel so an invalid --relay URL never strands an existing pairing.
    try:
        st = cstate.PairingState.generate(relay)
        qr_uri = st.qr_uri()
    except ProtocolError as exc:
        _emit_cli_error(
            t("companion pair: {msg}", msg=str(exc)),
            json_mode=json_mode,
            code=2,
        )
        sys.exit(2)
    existing = _load_existing_state_best_effort(cstate)
    if existing is not None:
        cruntime.delete_remote_channel(existing)
        cstate.clear_state()
    path = st.save()
    if json_mode:
        print(
            json.dumps(
                {
                    "paired": True,
                    "replaced": existing is not None,
                    "channel": st.channel,
                    "relay_url": relay,
                    "qr_uri": qr_uri,
                    "camera_enabled": bool(st.camera_enabled),
                    "state_path": str(path),
                },
                ensure_ascii=False,
            )
        )
        return
    if existing is not None:
        print(t("Replaced the existing pairing."))
    print(t("Companion pairing — scan this in diting-mobile:"))
    print()
    print(cstate.render_qr(qr_uri))
    print(t("relay:   {url}", url=relay))
    print(t("channel: {channel}", channel=st.channel))
    print(t("Saved to {path} (git-ignored — keep it secret).", path=path))


def _load_state_or_exit(cstate, *, json_mode: bool):
    """Load companion state for read/mutating commands, exiting 1 cleanly on
    corrupt JSON instead of raising a raw traceback."""
    try:
        return cstate.load_state()
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        _emit_cli_error(
            t(
                "Corrupt companion state ({err}). Run `diting companion unpair` "
                "or `diting companion pair` to reset.",
                err=str(exc),
            ),
            json_mode=json_mode,
            code=1,
        )
        sys.exit(1)


def _format_peer_summary(peer: dict) -> str:
    name = (peer.get("device_name") or "").strip()
    model = (peer.get("device_model") or "").strip()
    platform = (peer.get("platform") or "").strip()
    os_ver = (peer.get("os_version") or "").strip()
    app_ver = (peer.get("app_version") or "").strip()
    generic_names = {"iphone", "ipad", "ipod touch", "android", "mobile"}
    if name and model and name.lower() not in generic_names and name.lower() != model.lower():
        who = f"{name} ({model})"
    else:
        who = model or name or platform or str(peer.get("peer_id") or "mobile")
    parts = [who]
    if app_ver:
        parts.append(f"v{app_ver}" if not app_ver.startswith("v") else app_ver)
    if platform and os_ver:
        parts.append(f"{platform} {os_ver}")
    elif os_ver:
        parts.append(os_ver)
    return " · ".join(parts)


def _companion_status(*, json_mode: bool = False) -> None:
    from ..companion import state as cstate

    st = _load_state_or_exit(cstate, json_mode=json_mode)
    if json_mode:
        if st is None:
            print(json.dumps({"paired": False}, ensure_ascii=False))
        else:
            peers = cstate.load_paired_peers(st.channel)
            print(
                json.dumps(
                    {
                        "paired": True,
                        "channel": st.channel,
                        "relay_url": st.relay_url,
                        "last_seq": st.last_seq,
                        "camera_enabled": bool(st.camera_enabled),
                        "awaiting_peer": len(peers) == 0,
                        "peers": peers,
                    },
                    ensure_ascii=False,
                )
            )
        return
    if st is None:
        print(t("Not paired. Run `diting companion pair` to begin."))
        return
    peers = cstate.load_paired_peers(st.channel)
    print(t("Paired — channel {channel}", channel=st.channel))
    print(t("relay:   {url}", url=st.relay_url))
    if peers:
        for peer in peers:
            seen = peer.get("last_seen") or "—"
            print(
                t(
                    "mobile peer: {summary} (last active {ts})",
                    summary=_format_peer_summary(peer),
                    ts=seen,
                )
            )
    else:
        print(t("mobile peer: (awaiting phone QR scan / first sync)"))
    print(t("last sequence: {n}", n=st.last_seq))
    print(t("remote camera: on") if st.camera_enabled else t("remote camera: off"))
    print(t("Forwarding runs while `diting daemon`, `diting`, or `diting stream` is active."))


def _companion_unpair(*, json_mode: bool = False) -> None:
    from ..companion import runtime as cruntime
    from ..companion import state as cstate

    existing = _load_existing_state_best_effort(cstate)
    if existing is not None:
        cruntime.delete_remote_channel(existing)
    removed = cstate.clear_state()
    if json_mode:
        print(json.dumps({"paired": False, "removed": bool(removed)}, ensure_ascii=False))
        return
    if removed:
        print(t("Unpaired."))
    else:
        print(t("Not paired; nothing to remove."))


def _companion_camera(argv: list[str]) -> None:
    """`diting companion camera {on|off|status} [--json]` — the remote-camera opt-in.

    `on` proves the macOS camera grant in the foreground (a background
    daemon can't surface the TCC prompt) before enabling; if the grant is
    denied it stays off and says so."""
    from ..companion import runtime as cruntime
    from ..companion import state as cstate

    json_mode = "--json" in argv
    args = [a for a in argv if a != "--json"]
    if len(args) > 1:
        _emit_cli_error(
            t("companion: unknown option {opt!r}", opt=args[1]),
            json_mode=json_mode,
            code=2,
        )
        sys.exit(2)
    action = args[0] if args else "status"
    if action not in ("status", "off", "on"):
        _emit_cli_error(
            t(
                "companion camera: unknown action {action!r} (use on / off / status)",
                action=action,
            ),
            json_mode=json_mode,
            code=2,
        )
        sys.exit(2)

    st = _load_state_or_exit(cstate, json_mode=json_mode)
    if st is None:
        if action == "status":
            if json_mode:
                print(json.dumps({"paired": False, "camera_enabled": False}))
            else:
                print(t("Not paired. Run `diting companion pair` first."))
            return
        _emit_cli_error(
            t("Not paired. Run `diting companion pair` first."),
            json_mode=json_mode,
            code=1,
        )
        sys.exit(1)
    if action == "status":
        if json_mode:
            print(json.dumps({"paired": True, "camera_enabled": bool(st.camera_enabled)}))
        else:
            print(t("Remote camera: on") if st.camera_enabled else t("Remote camera: off"))
        return
    if action == "off":
        cruntime.disable_camera()
        if json_mode:
            print(json.dumps({"paired": True, "camera_enabled": False}))
        else:
            print(t("Remote camera disabled."))
        return
    # action == "on"
    if not json_mode:
        # Rationale before the system prompt: say plainly what it's for, so
        # the user grants with full context (higher trust + grant rate).
        print(t("diting captures this Mac's camera ONLY when you start a "
                "session from your paired phone. The capture indicator light "
                "stays on the whole time; frames are end-to-end encrypted."))
        print(t("Testing camera access (a permission prompt may appear)…"))
    ok, status, frame = cruntime.enable_camera()
    if ok:
        if json_mode:
            print(
                json.dumps({
                    "paired": True,
                    "camera_enabled": True,
                    "status": status,
                    "width": frame["w"],
                    "height": frame["h"],
                })
            )
        else:
            print(
                t("Remote camera enabled ({w}×{h} test frame captured).",
                  w=frame["w"], h=frame["h"])
            )
        return
    if status == "no_helper":
        _emit_cli_error(
            t("Helper not found — install diting.app first."),
            json_mode=json_mode,
            code=1,
        )
        sys.exit(1)
    if status == "unsupported":
        _emit_cli_error(
            t(
                "The installed helper is out of date (no camera support). "
                "Rebuild it with `make helper` (or reinstall diting), then retry."
            ),
            json_mode=json_mode,
            code=1,
        )
        sys.exit(1)
    if status == "not_paired":
        _emit_cli_error(
            t("Not paired. Run `diting companion pair` first."),
            json_mode=json_mode,
            code=1,
        )
        sys.exit(1)
    if status == "error":
        _emit_cli_error(
            t(
                "Camera test capture failed ({status}). Check that the camera "
                "is available and not blocked by another app, then retry.",
                status=t(status),
            ),
            json_mode=json_mode,
            code=1,
        )
        sys.exit(1)
    _emit_cli_error(
        t(
            "Camera access {status}. Grant it in System Settings → "
            "Privacy & Security → Camera, then retry.",
            status=t(status),
        ),
        json_mode=json_mode,
        code=1,
    )
    sys.exit(1)


