"""Companion pairing and remote camera CLI subcommand (``diting companion``)."""

from __future__ import annotations

import os
import sys

from ..i18n import t
from .registry import _render_help

def _run_companion(argv: list[str]) -> None:
    """`diting companion {pair|status|unpair}` — manage mobile pairing.

    Companion modules are imported lazily so the crypto/QR dependencies
    do not load on the hot TUI / stream path."""
    if argv and argv[0] in ("--help", "-h"):
        print(_render_help("companion"), end="")
        return
    action = argv[0] if argv else "status"
    if action == "pair":
        _companion_pair(argv[1:])
    elif action == "status":
        _companion_status()
    elif action == "unpair":
        _companion_unpair()
    elif action == "camera":
        _companion_camera(argv[1:])
    else:
        print(
            t("companion: unknown action {action!r} (use pair / status / unpair / camera)",
              action=action) + "\n",
            file=sys.stderr,
        )
        sys.exit(2)


def _companion_relay_url(argv: list[str]) -> str:
    for i, a in enumerate(argv):
        if a == "--relay" and i + 1 < len(argv):
            return argv[i + 1]
        if a.startswith("--relay="):
            return a.split("=", 1)[1]
    env = os.environ.get("DITING_COMPANION_RELAY")
    if env:
        return env
    from .. import companion
    return companion.DEFAULT_RELAY_URL


def _companion_pair(argv: list[str]) -> None:
    from ..companion import runtime as cruntime
    from ..companion import state as cstate

    relay = _companion_relay_url(argv)
    existing = cstate.load_state()
    if existing is not None:
        cruntime.delete_remote_channel(existing)
    st = cstate.PairingState.generate(relay)
    path = st.save()
    if existing is not None:
        print(t("Replaced the existing pairing."))
    print(t("Companion pairing — scan this in diting-mobile:"))
    print()
    print(cstate.render_qr(st.qr_uri()))
    print(t("relay:   {url}", url=relay))
    print(t("channel: {channel}", channel=st.channel))
    print(t("Saved to {path} (git-ignored — keep it secret).", path=path))


def _companion_status() -> None:
    from ..companion import state as cstate

    st = cstate.load_state()
    if st is None:
        print(t("Not paired. Run `diting companion pair` to begin."))
        return
    print(t("Paired — channel {channel}", channel=st.channel))
    print(t("relay:   {url}", url=st.relay_url))
    print(t("last sequence: {n}", n=st.last_seq))
    print(t("remote camera: on") if st.camera_enabled else t("remote camera: off"))
    print(t("Forwarding runs while `diting` or `diting stream` is active."))


def _companion_unpair() -> None:
    from ..companion import runtime as cruntime
    from ..companion import state as cstate

    existing = cstate.load_state()
    if existing is not None:
        cruntime.delete_remote_channel(existing)
    if cstate.clear_state():
        print(t("Unpaired."))
    else:
        print(t("Not paired; nothing to remove."))


def _companion_camera(argv: list[str]) -> None:
    """`diting companion camera {on|off|status}` — the remote-camera opt-in.

    `on` proves the macOS camera grant in the foreground (a background
    daemon can't surface the TCC prompt) before enabling; if the grant is
    denied it stays off and says so."""
    from ..companion import runtime as cruntime
    from ..companion import state as cstate

    st = cstate.load_state()
    if st is None:
        print(t("Not paired. Run `diting companion pair` first."))
        return
    action = argv[0] if argv else "status"
    if action == "status":
        print(t("Remote camera: on") if st.camera_enabled else t("Remote camera: off"))
        return
    if action == "off":
        cruntime.disable_camera()
        print(t("Remote camera disabled."))
        return
    if action == "on":
        # Rationale before the system prompt: say plainly what it's for, so
        # the user grants with full context (higher trust + grant rate).
        print(t("diting captures this Mac's camera ONLY when you start a "
                "session from your paired phone. The capture indicator light "
                "stays on the whole time; frames are end-to-end encrypted."))
        print(t("Testing camera access (a permission prompt may appear)…"))
        ok, status, frame = cruntime.enable_camera()
        if ok:
            print(
                t("Remote camera enabled ({w}×{h} test frame captured).",
                  w=frame["w"], h=frame["h"])
            )
            return
        if status == "no_helper":
            print(
                t("Helper not found — install diting-tianer.app first."),
                file=sys.stderr,
            )
            sys.exit(1)
        if status == "unsupported":
            print(
                t("The installed helper is out of date (no camera support). "
                  "Rebuild it with `make helper` (or reinstall diting), then "
                  "retry."),
                file=sys.stderr,
            )
            sys.exit(1)
        print(
            t("Camera access {status}. Grant it in System Settings → "
              "Privacy & Security → Camera, then retry.", status=status),
            file=sys.stderr,
        )
        sys.exit(1)
    print(
        t("companion camera: unknown action {action!r} (use on / off / status)",
          action=action) + "\n",
        file=sys.stderr,
    )
    sys.exit(2)


