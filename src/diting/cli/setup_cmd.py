"""Permission setup, self-update, helper readiness, and TUI launch."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time

from .. import familiarity as _familiarity
from .. import i18n
from ..i18n import pad_cells, t
from ..network import load_inventory
from . import _backend
from .args import _scan_interval
from .registry import _emit_cli_error, _render_help

# ---------- setup (drive + verify TCC grants) ----------

_SETUP_LABELS = {
    "location": "Location Services",
    "bluetooth": "Bluetooth",
    "notifications": "Notifications",
}


# Short Location settle (seconds) for setup's prompt-launch pre-check, so the
# helper window is not held back by the helper's ~4 s registration-settle on a
# fresh install. A genuinely-granted system still resolves fast via the delegate
# callback; the accurate default settle is reserved for --json / non-interactive.
_PRECHECK_SETTLE = 1.2


def _setup_indent() -> str:
    """Leading pad for setup's human output, from `DITING_SETUP_INDENT` (a
    non-negative integer count of spaces). The installer sets it so the setup
    lines align under its own framed steps. Absent / unparsable → no indent."""
    try:
        n = int(os.environ.get("DITING_SETUP_INDENT", "") or 0)
    except ValueError:
        n = 0
    return " " * max(0, n)


def _sprint(text: str = "") -> None:
    """print() for setup's human terminal output, left-padded by
    `DITING_SETUP_INDENT`. Blank input prints a bare blank line (no trailing
    spaces). `--json` output never routes through here."""
    if not text:
        print()
        return
    pad = _setup_indent()
    if not pad:
        print(text)
        return
    print("\n".join(pad + line if line else line for line in text.split("\n")))


def _setup_state_json(state: dict) -> dict:
    from .. import permission as _perm
    notif = state["notifications"]
    return {
        "location": _perm.is_authorized(state["location"]),
        "bluetooth": _perm.is_authorized(state["bluetooth"]),
        # Notifications is a status string (or None when unverifiable);
        # collapse to a bool for the machine surface, None preserved.
        "notifications": None if notif is None else _perm.is_authorized(notif),
        "ready": _perm.is_ready(state),
    }


def _setup_word(v) -> str:
    """Human status word for a grant value (status string for
    location/bluetooth; bool/None for notifications)."""
    from .. import permission as _perm
    if _perm.is_authorized(v):
        return t("granted")
    if v is None or v == "unknown":
        return t("unknown")
    if v is False or _perm.is_denied(v):
        return t("not granted")
    return t("waiting")  # not_determined — the prompt is pending


def _setup_label(key: str) -> str:
    raw = _SETUP_LABELS.get(key)
    return t(raw) if raw is not None else key


def _print_setup_human(state: dict) -> None:
    for k in ("location", "bluetooth", "notifications"):
        _sprint(f"  {pad_cells(_setup_label(k), 20)} {_setup_word(state[k])}")


def _maybe_report_notifications(state: dict) -> None:
    from .. import permission as _perm
    n = state["notifications"]
    if _perm.is_authorized(n):
        return
    if n is None or n == "unknown":
        _sprint(t("note: Notifications grant could not be verified (older helper)."))
    else:
        _sprint(t("note: Notifications not granted — `--notify` alerts stay silent "
                  "until you enable it."))


def _route_denied_to_settings(key: str) -> None:
    from .. import permission as _perm
    label = _setup_label(key)
    _perm.open_settings_pane(key)
    _sprint()
    _sprint(t("{label} looks denied — macOS will not prompt again.", label=label))
    _sprint(t("Opening System Settings → Privacy & Security → {label}.", label=label))
    _sprint(t("Enable diting-tianer there, then re-run `diting setup`."))


def _run_update(args: list[str]) -> None:
    """`diting update` — resolve the latest release, compare with the running
    version, and (unless `--check` / `--json`) re-run the canonical installer
    pinned to it so the binary AND helper bundle refresh together."""
    rest = list(args)
    if "--help" in rest or "-h" in rest:
        print(_render_help("update"), end="")
        return
    from .. import __version__
    from .. import update as _update

    json_mode = "--json" in rest
    check_only = "--check" in rest
    rest = [a for a in rest if a not in ("--json", "--check")]
    if rest:
        _emit_cli_error(
            t("diting {cmd}: unknown option {opt!r}", cmd="update", opt=rest[0]),
            json_mode=json_mode,
            code=2,
        )
        sys.exit(2)
    current = _update.normalize(__version__)

    try:
        tag = _update.fetch_latest_tag()
    except Exception as exc:  # noqa: BLE001 — network/parse: report, no traceback
        msg = f"could not check for updates: {exc}"
        if json_mode:
            print(json.dumps({"error": msg, "code": 1}), file=sys.stderr)
        else:
            print(t("diting update: {msg}", msg=msg), file=sys.stderr)
        sys.exit(1)

    latest = _update.normalize(tag)
    available = _update.is_newer(latest, current)

    if json_mode:
        print(json.dumps(
            {"current": current, "latest": latest, "update_available": available},
            ensure_ascii=False,
        ))
        sys.exit(0)

    if not available:
        print(t("diting {current} is already the latest release.", current=current))
        sys.exit(0)

    print(t("update available: {current} → {latest}", current=current, latest=latest))
    brew_managed = _update.is_homebrew_install()
    if check_only:
        if brew_managed:
            print(t("Run `brew upgrade --cask diting` to install it."))
        else:
            print(t("Run `diting update` (without --check) to install it."))
        sys.exit(0)

    if brew_managed:
        print(t("updating diting via Homebrew (`brew upgrade --cask diting`) …"))
        try:
            rc = _update.run_homebrew_upgrade()
        except Exception as exc:  # noqa: BLE001
            print(t("diting update: {msg}", msg=str(exc)), file=sys.stderr)
            sys.exit(1)
        sys.exit(rc)

    if not getattr(sys, "frozen", False):
        print(t("note: this looks like a source checkout; update installs the "
                "released binary to ~/.local/bin."), file=sys.stderr)
    print(t("updating diting to {latest} …", latest=latest))
    rc = _update.run_installer(tag, lang=i18n.get_lang())
    sys.exit(rc)


def _run_setup(args: list[str]) -> None:
    """`diting setup` — drive + verify the macOS TCC grants the helper
    needs (Location / Bluetooth required, Notifications best-effort), so
    the user grants once instead of re-prompting at first launch."""
    rest = list(args)
    if "--help" in rest or "-h" in rest:
        print(_render_help("setup"), end="")
        return
    from .. import _helper
    from .. import permission as _perm

    json_mode = "--json" in rest
    rest = [a for a in rest if a != "--json"]
    if rest:
        _emit_cli_error(
            t("diting {cmd}: unknown option {opt!r}", cmd="setup", opt=rest[0]),
            json_mode=json_mode,
            code=2,
        )
        sys.exit(2)
    noninteractive = (
        json_mode
        or not sys.stdout.isatty()
        or bool(os.environ.get("DITING_SETUP_NONINTERACTIVE"))
    )

    binary = _helper.find_helper() or _helper.try_build()
    if binary is None:
        msg = (
            "diting-tianer helper not found and could not be built; "
            "install it (see the README) or build helper/ with the Swift toolchain"
        )
        if json_mode:
            print(json.dumps({"error": msg, "code": 1}), file=sys.stderr)
        else:
            print(t("diting setup: {msg}", msg=msg), file=sys.stderr)
        sys.exit(1)

    # Detect which read-only status probes this helper supports ONCE, so
    # the verification poll uses non-prompting checks (no stacked prompts)
    # and doesn't re-grep `--help` every tick.
    caps = _perm.detect_caps(binary)

    # Non-interactive (non-TTY / CI / --json): probe once with the ACCURATE
    # default settle, report, no bundle open, no blocking.
    if noninteractive:
        state = _perm.probe(binary, caps=caps)
        if json_mode:
            print(json.dumps(_setup_state_json(state), ensure_ascii=False))
            sys.exit(0 if _perm.is_ready(state) else 1)
        _print_setup_human(state)
        if not _perm.is_ready(state):
            print(t("Run `diting setup` in an interactive terminal to grant the "
                    "missing permissions."), file=sys.stderr)
        sys.exit(0 if _perm.is_ready(state) else 1)

    # Interactive drive-and-verify.
    if _helper.bundle_path(binary) is None:
        print(t("diting setup: the helper is not in an .app bundle, so the macOS "
                "prompts cannot be triggered. Reinstall the helper bundle."),
              file=sys.stderr)
        _print_setup_human(_perm.probe(binary, caps=caps))
        sys.exit(1)

    # Prompt-launch pre-check: SHORT Location settle so we don't stall the
    # helper window on a fresh install's ~4 s registration-settle. A
    # genuinely-granted system still resolves quickly via the delegate
    # callback, so the already-granted fast path stays fast too.
    state = _perm.probe(binary, caps=caps, settle=_PRECHECK_SETTLE)
    if _perm.is_ready(state):
        _sprint(t("All required permissions are already granted."))
        _maybe_report_notifications(state)
        sys.exit(0)

    _sprint(t("Setting up macOS permissions for diting's helper."))
    _sprint(t("Click Allow on each prompt as it appears (one at a time)."))
    _sprint(t("(Ctrl+C to stop.)"))
    _sprint()
    _perm.open_bundle(binary, lang=i18n.get_lang())

    # Read-only probes are fast and prompt-free, so poll snappily.
    interval, timeout = 1.0, 180.0
    # The helper requests Notifications LAST and it is best-effort. Once the
    # REQUIRED grants land, give the user this long to answer the still-pending
    # Notifications prompt before reporting — bounded, so setup never blocks on
    # it indefinitely.
    notif_grace = 30.0
    waited = 0.0
    ready_at = None
    opened_panes: set[str] = set()
    last = {k: state[k] for k in _perm.ALL}
    try:
        while waited < timeout:
            time.sleep(interval)
            waited += interval
            state = _perm.probe(binary, caps=caps)
            current = {k: state[k] for k in _perm.ALL}
            if current != last:
                _sprint(t("  Location: {loc}    Bluetooth: {bt}    Notifications: {nt}",
                          loc=_setup_word(state["location"]),
                          bt=_setup_word(state["bluetooth"]),
                          nt=_setup_word(state["notifications"])))
                last = current
            if _perm.is_ready(state):
                if ready_at is None:
                    ready_at = waited
                # Wait for the best-effort Notifications prompt to settle
                # (granted / denied), but only up to the bounded grace. A
                # `None` (older helper that can't verify it) is not worth
                # waiting on.
                notif = state["notifications"]
                notif_settled = notif is None or notif != "not_determined"
                if notif_settled or (waited - ready_at) >= notif_grace:
                    _sprint(t("✓ all required permissions granted."))
                    _maybe_report_notifications(state)
                    return
            else:
                # Route to Settings ONLY on a settled denial of a REQUIRED
                # grant (macOS won't re-prompt). A `not_determined` grant
                # means the prompt is still pending — keep waiting, don't
                # mislabel it.
                for key in _perm.REQUIRED:
                    if _perm.is_denied(state[key]) and key not in opened_panes:
                        opened_panes.add(key)
                        _route_denied_to_settings(key)
    except KeyboardInterrupt:
        _sprint()
        _sprint(t("Stopped. Re-run `diting setup` to finish granting."))
        sys.exit(130)
    _sprint()
    _sprint(t("Timed out waiting for grants. Current state:"))
    _print_setup_human(state)
    _sprint(t("Re-run `diting setup` after granting, or use the System Settings "
            "steps above."))
    sys.exit(1)



def _run_tui(
    *,
    log_path: str | None = None,
    notify: bool = False,
    ble_presence_gate_s: float = 5.0,
    scene: str = "home",
    scene_source: str = "default",
    lan_active_probe: bool = True,
    lan_upnp_fetch: bool = True,
) -> None:
    # Imported lazily so `diting once` and `diting watch` do not
    # pull in textual / rich on every invocation.
    from ..tui import DitingApp

    # _ensure_helper_ready resolves the binary path AND, when the
    # detected helper predates 0.5.0 (no `ble-scan` subcommand),
    # falls back to a freshly-built in-repo bundle. We pass the
    # path it returns through so the BLE poller does not re-pick
    # whichever stale older copy find_helper() may still see.
    ble_binary = _ensure_helper_ready()
    abs_log_path = os.path.abspath(log_path) if log_path else None
    if abs_log_path:
        # Surface the resolved path BEFORE entering the alt-screen
        # so the user can see where their data is going. Especially
        # useful for the timestamped default case where the user
        # passed --log without a value and won't otherwise know the
        # filename.
        print(t("note: writing JSONL events to {path}", path=abs_log_path))
    backend = _backend.get_wifi_backend()()
    inv = load_inventory()
    DitingApp(
        backend, inv,
        scan_interval=_scan_interval(),
        ble_helper_path=ble_binary,
        ble_presence_gate_s=ble_presence_gate_s,
        scene=scene,
        scene_source=scene_source,
        event_log_path=log_path,
        notify=notify,
        lan_active_probe=lan_active_probe,
        lan_upnp_fetch=lan_upnp_fetch,
        familiarity_store_path=str(_familiarity.default_store_path()),
    ).run()
    # Post-exit hint pointing at the analyze command. Prints AFTER
    # the alt-screen tears down so the user sees it on the same
    # terminal scroll-back where they read the start-up note. We
    # only print when a log was actually written; otherwise the
    # hint would suggest analysing an empty path.
    if abs_log_path and os.path.isfile(abs_log_path):
        print()
        print(t(
            "tip: summarise this session with\n"
            "       diting analyze {path}",
            path=abs_log_path,
        ))



def _ensure_helper_ready() -> str | None:
    """Ensure the Swift helper exists, supports the BLE subcommand, and
    has Location Services permission before the TUI launches.

    Steps, each silent unless something needs the user's attention:

    1. Locate the helper. Build it from `helper/build.sh` if not found
       and the Swift toolchain is available (works for the editable /
       cloned install, where the source ships next to the package).
    2. Detect a stale 0.4.0-era bundle (no `ble-scan` subcommand) and
       prefer a freshly-built in-repo helper instead, so the BLE
       poller does not silently die against an old binary that only
       answers ``scan``.
    3. Probe Location Services with a one-shot ``scan`` call. If
       missing, ``open`` the .app so macOS shows the prompt, then
       poll every 2 s until permission lands.

    Returns the binary path that the caller should use for both Wi-Fi
    and BLE pollers, or ``None`` when no helper could be resolved
    (the TUI then runs with redacted scan rows / disabled BLE view).
    """
    from .. import _helper, permission

    binary = _helper.find_helper()
    if binary is None:
        binary = _helper.try_build()
    if binary is None:
        print(t(
            "note: diting-tianer not found and could not be built.\n"
            "      Scan list will be TCC-redacted. To fix, install the\n"
            "      Swift toolchain (Xcode CLT) and rerun, or build helper/\n"
            "      manually. See README's helper section."
        ))
        print()
        return None

    # 0.7.0 prefers the in-repo bundle, but a 0.4.0-era copy left in
    # /Applications by older docs is still a valid fallback target.
    # Such a bundle answers `scan` correctly but has no `ble-scan`
    # subcommand, so spawning it for the BLE poller dies with rc=64
    # and the panel wedges. Detect the staleness up front and rebuild
    # the in-repo bundle when available.
    if not _helper.has_ble_scan_subcommand(binary):
        bundle = _helper.bundle_path(binary)
        print(t(
            "note: installed helper at {bundle} predates 0.5.0 (no\n"
            "      ble-scan subcommand). The BLE view would wedge\n"
            "      forever. Rebuilding the in-repo helper to use\n"
            "      instead — replace the installed copy at your\n"
            "      convenience.",
            bundle=bundle or binary,
        ))
        rebuilt = _helper.try_build()
        if rebuilt is not None and _helper.has_ble_scan_subcommand(rebuilt):
            binary = rebuilt
            print(t("Using freshly-built helper at {path}.", path=binary))
        else:
            print(t(
                "warning: could not build a 0.5.0-capable helper. The\n"
                "         BLE view will show an 'incompatible helper'\n"
                "         placeholder; remove the old bundle from\n"
                "         /Applications and run `make helper` to fix."
            ))
        print()

    # Probe BOTH grants up front using read-only TCC status subcommands when
    # the helper supports them (falling back to the legacy functional probes
    # only on older helpers). Using read-only probes avoids stalling startup
    # when the Bluetooth radio is powered off or zero APs are nearby, and
    # prevents stacking extra TCC prompts on top of the helper bundle GUI.
    #
    # The probes are wrapped in a startup splash so the multi-second
    # blocking work is *legible* to the user rather than reading as a frozen
    # terminal. The splash adds no measurable latency vs the bare probes;
    # see `splash.py`.
    from .. import splash as _splash
    caps = permission.detect_caps(binary)

    def _location_granted() -> bool:
        if caps["location_status"]:
            return permission.is_authorized(_helper.location_status(binary))
        return _helper.has_permission(binary)

    def _bluetooth_granted() -> bool:
        if caps["bluetooth_auth"]:
            return permission.is_authorized(
                _helper.bluetooth_authorization_status(binary)
            )
        return _helper.has_bluetooth_permission(binary)

    helper_label = t("helper located")
    location_label = t("checking Location Services")
    bluetooth_label = t("checking Bluetooth")
    steps = [
        # Step 1 is a confirmation that we already have the helper —
        # always succeeds at this point because the `find_helper` /
        # `try_build` / version-rebuild prose above returned the
        # binary path. Surfacing it as a step gives the splash three
        # rows to render instead of two, and confirms to the user
        # that the helper-locate phase already completed.
        (helper_label, lambda: True),
        (location_label, _location_granted),
        (bluetooth_label, _bluetooth_granted),
    ]
    probe_results = _splash.run_with_splash(steps)
    location_ok = probe_results[1]
    bluetooth_ok = probe_results[2]
    if location_ok and bluetooth_ok:
        return binary

    bundle = _helper.bundle_path(binary)
    if bundle is None:
        # Standalone binary outside a bundle — no UI to launch the
        # macOS prompts. The TUI will run but with degraded data
        # surfaces (redacted scan + empty BLE).
        print(t(
            "note: helper found but not in an .app bundle; cannot trigger\n"
            "      macOS permission prompts. Scan list will be redacted\n"
            "      and BLE view will be empty."
        ))
        print()
        return binary

    # Tell the user exactly which grants are missing so they know what
    # to expect when the bundle window opens.
    missing: list[str] = []
    if not location_ok:
        missing.append(t("Location Services (Wi-Fi scan list)"))
    if not bluetooth_ok:
        missing.append(t("Bluetooth (BLE devices view)"))
    need_loc = not location_ok
    need_bt = not bluetooth_ok
    print()
    print(t("Permissions needed"))
    print(t("  A helper window is opening — click Allow on each prompt "
            "(granted once, kept):"))
    print()
    for item in missing:
        print(f"    •  {item}")
    print()
    print(t("  Ctrl+C skips — the affected views stay limited until granted."))
    print()
    try:
        # `open --env KEY=VALUE` bridges our process env into the
        # LaunchServices-spawned bundle. Without this, the bundle would
        # inherit the user's login session env, which doesn't know
        # anything about diting's --lang flag, and the popup window
        # would show English even when the user is running
        # `diting --lang zh`. We pass DITING_LANG explicitly so the
        # Swift HelperAppDelegate's HelperStrings struct picks the
        # right localisation.
        #
        # `--args -AppleLanguages '(<tag>)'` additionally forces
        # Cocoa's NSUserDefaults for the launched process to pick
        # the matching `.lproj`, so the macOS TCC prompt headers
        # and prompt bodies render in the same language as the
        # status window. Without this, Bundle.preferredLocalizations
        # can disagree with Locale.preferredLanguages and the user
        # sees a mixed-language stack (the screenshot that motivated
        # the helper-install-flow-and-branding change).
        bundle_tag = "zh-Hans" if i18n.get_lang() == i18n.ZH else "en"
        open_argv = [
            "/usr/bin/open",
            "-n",
            "--env", f"DITING_LANG={i18n.get_lang()}",
            bundle,
            "--args", "-AppleLanguages", f"({bundle_tag})", "--setup",
        ]
        proc = subprocess.Popen(
            open_argv,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        if proc is not None and hasattr(proc, "wait"):
            try:
                proc.wait(timeout=10)
            except (OSError, subprocess.SubprocessError):
                pass
    except (OSError, subprocess.SubprocessError) as e:
        print(t("  failed to open helper: {err}", err=e))
        return binary

    waited = 0.0
    interval = 2.0
    timeout = 180.0
    last_status: tuple[bool, bool] = (location_ok, bluetooth_ok)
    try:
        while waited < timeout:
            time.sleep(interval)
            waited += interval
            location_ok = _location_granted()
            bluetooth_ok = _bluetooth_granted()
            # Update a clean per-permission line as each Allow lands — no
            # accumulating dots, only the permissions we're actually waiting on.
            current = (location_ok, bluetooth_ok)
            if current != last_status:
                last_status = current
                parts = []
                if need_loc:
                    parts.append(t("Location: {m}",
                                   m=t("granted") if location_ok else t("waiting")))
                if need_bt:
                    parts.append(t("Bluetooth: {m}",
                                   m=t("granted") if bluetooth_ok else t("waiting")))
                print("  " + "    ".join(parts))
            if location_ok and bluetooth_ok:
                print(t("  ✓ All set — starting diting."))
                # Brief pause lets the helper window show its
                # confirmation message before auto-quitting.
                time.sleep(0.5)
                return binary
        print(t(
            "  Not all permissions were granted after {n}s — starting with\n"
            "  limited views. Grant them and rerun diting to unlock the rest.",
            n=int(timeout),
        ))
    except KeyboardInterrupt:
        print()
        print(t("  Skipped — starting with the permissions already in place."))
    return binary

