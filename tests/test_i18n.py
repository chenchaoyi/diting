"""Coverage for the static-at-launch i18n module: language detection,
catalog lookup with fallback, format-string substitution, and the
CJK-aware cell-width padding helper."""

from __future__ import annotations

import pytest

from diting import i18n


@pytest.fixture(autouse=True)
def _restore_lang():
    """Each test runs with a clean language state and leaves the
    process-wide default intact for the next test, since diting
    sets the language exactly once at startup."""
    saved = i18n.get_lang()
    try:
        yield
    finally:
        i18n.set_lang(saved)


# ---------- detect_default_lang ----------


def test_detect_explicit_diting_lang_wins_over_locale():
    env = {"DITING_LANG": "en", "LANG": "zh_CN.UTF-8"}
    assert i18n.detect_default_lang(env) == i18n.EN


def test_detect_zh_from_lang_env():
    env = {"LANG": "zh_CN.UTF-8"}
    assert i18n.detect_default_lang(env) == i18n.ZH


def test_detect_zh_from_lc_all_overrides_lang():
    env = {"LC_ALL": "zh_CN.UTF-8", "LANG": "en_US.UTF-8"}
    assert i18n.detect_default_lang(env) == i18n.ZH


def test_detect_falls_back_to_english():
    assert i18n.detect_default_lang({}) == i18n.EN
    assert i18n.detect_default_lang({"LANG": "fr_FR.UTF-8"}) == i18n.EN


def test_detect_ignores_invalid_diting_lang_value():
    """A typo in the env should not silently route to a language we
    cannot serve — fall through to locale detection instead."""
    env = {"DITING_LANG": "ja", "LANG": "zh_CN.UTF-8"}
    assert i18n.detect_default_lang(env) == i18n.ZH


# ---------- resolve_lang ----------


def test_resolve_cli_override_wins_over_env():
    env = {"DITING_LANG": "zh"}
    assert i18n.resolve_lang(i18n.EN, env) == i18n.EN


def test_resolve_no_override_uses_env():
    env = {"DITING_LANG": "zh"}
    assert i18n.resolve_lang(None, env) == i18n.ZH


def test_resolve_rejects_unknown_cli_value():
    with pytest.raises(ValueError):
        i18n.resolve_lang("ja", {})


# ---------- t() ----------


def test_t_returns_english_when_lang_is_english():
    i18n.set_lang(i18n.EN)
    assert i18n.t("Connection") == "Connection"


def test_t_falls_back_to_english_when_zh_key_missing(monkeypatch):
    """A new English string should not blank the UI just because the
    Chinese catalog has not been updated yet."""
    monkeypatch.setattr(i18n, "_ZH", {})
    i18n.set_lang(i18n.ZH)
    assert i18n.t("brand-new string with no translation") == (
        "brand-new string with no translation"
    )


def test_t_substitutes_placeholders(monkeypatch):
    monkeypatch.setattr(i18n, "_ZH", {"hello {name}": "你好 {name}"})
    i18n.set_lang(i18n.ZH)
    assert i18n.t("hello {name}", name="ccy") == "你好 ccy"


def test_t_substitutes_in_english_too(monkeypatch):
    """Format-string semantics must work even when the language is
    English and no lookup happens, since call sites should not branch
    on the active language."""
    i18n.set_lang(i18n.EN)
    assert i18n.t("ch{n}", n=48) == "ch48"


# ---------- pad_cells ----------


def test_pad_cells_pads_ascii_to_target_width():
    assert i18n.pad_cells("ab", 6) == "ab    "


def test_pad_cells_treats_cjk_as_two_cells_each():
    """'连接' is 4 cells, so reaching 10 requires 6 spaces — using
    str.ljust here would over-pad and break column alignment."""
    assert i18n.pad_cells("连接", 10) == "连接      "


def test_pad_cells_returns_unchanged_if_already_wide():
    assert i18n.pad_cells("toolong", 4) == "toolong"


def test_pad_cells_handles_mixed_ascii_and_cjk():
    # 'SSID 信号' = 4 + 1 + 4 = 9 cells
    assert i18n.pad_cells("SSID 信号", 12) == "SSID 信号   "


# ---------- set_lang validation ----------


def test_set_lang_rejects_unknown_value():
    with pytest.raises(ValueError):
        i18n.set_lang("ja")


# ---------- v1.7.2 ZH catalog gaps from the 2026-05-25 audit -------

def test_zh_catalog_has_lan_probe_help_string():
    """The shift-P keybinding help line — the single concatenated EN
    sentence at `tui.py:609-611` — must be translated; the audit
    found it falling through to English in the help modal."""
    i18n.set_lang(i18n.ZH)
    key = (
        "LAN view, public scene only: open consent modal for a "
        "one-shot active probe (NBNS / SSDP / mDNS) — see below"
    )
    rendered = i18n.t(key)
    assert rendered != key, "ZH catalog still falling through to EN"
    assert "LAN 视图" in rendered
    assert "公共场景" in rendered
    assert "NBNS / SSDP / mDNS" in rendered


def test_zh_catalog_translates_service_sort_token():
    """`"service": "service"` was self-mapped, leaking `排序：service`
    on the Bonjour panel border subtitle."""
    i18n.set_lang(i18n.ZH)
    assert i18n.t("service") == "服务"


def test_zh_catalog_translates_noise_snr_heading():
    """Basics-modal section heading was self-mapped while every peer
    heading is translated."""
    i18n.set_lang(i18n.ZH)
    assert i18n.t("Noise / SNR") == "Noise / 信噪比"


def test_zh_catalog_preserves_leading_space_on_ago_key():
    """`" ago" -> "前"` dropped the leading space, producing `8s前` at
    every `_format_duration_short(ago) + t(" ago")` site while the
    `"  · {n}s ago"` template form rendered `5s 前...` (with space).
    The two forms now read consistently."""
    i18n.set_lang(i18n.ZH)
    assert i18n.t(" ago") == " 前"
    # Verify the concat-at-call-site shape that callers actually use.
    assert "8s" + i18n.t(" ago") == "8s 前"


def test_zh_catalog_keeps_apple_companion_brand_verbatim():
    """`Apple Companion -> Apple 配对` read as Bluetooth pairing in
    Chinese — wrong mental model for Continuity handoff."""
    i18n.set_lang(i18n.ZH)
    assert i18n.t("Apple Companion") == "Apple Companion"
    # And the misleading translation MUST NOT survive.
    assert "配对" not in i18n.t("Apple Companion")


def test_zh_catalog_keeps_apple_proximity_brand_verbatim():
    """Half-translated `Apple 邻近` was an incomplete adjective
    phrase; revert to brand verbatim like AirPlay / AirPods."""
    i18n.set_lang(i18n.ZH)
    assert i18n.t("Apple Proximity") == "Apple Proximity"
    assert "邻近" not in i18n.t("Apple Proximity")


def test_zh_catalog_reorders_between_ads_hint_value_last():
    """EN `~1772 ms between ads` in ZH should put the value last
    (`广告间隔约 1772 ms`), not echo the EN word order."""
    i18n.set_lang(i18n.ZH)
    rendered = i18n.t("~{n} ms between ads", n="1772")
    assert rendered == "广告间隔约 1772 ms"
    # The EN render goes through `t()` too — verify it didn't break.
    i18n.set_lang(i18n.EN)
    assert i18n.t("~{n} ms between ads", n="1772") == "~1772 ms between ads"


def test_zh_catalog_has_census_summary_strings():
    """The at-launch census summary row strings must be translated, not
    fall through to EN in the events modal."""
    i18n.set_lang(i18n.ZH)
    assert i18n.t("session start") == "会话开始"
    assert i18n.t("enter to expand") == "回车展开"
    assert i18n.t("enter to collapse") == "回车收起"


def test_zh_catalog_preserves_placeholder_in_devices_present():
    """The `{n}` count placeholder must survive translation (and render
    exactly once) in both locales."""
    i18n.set_lang(i18n.ZH)
    rendered = i18n.t("{n} devices already present", n=20)
    assert rendered == "已在场 20 个设备"
    assert rendered.count("20") == 1
    i18n.set_lang(i18n.EN)
    assert i18n.t("{n} devices already present", n=20) == "20 devices already present"


# --- polish-event-rendering: fit_cells ellipsis variant ---

def test_fit_cells_ellipsis_marks_truncation():
    from diting.i18n import cell_len, fit_cells
    out = fit_cells("Device Information", 16, ellipsis=True)
    assert out.endswith("…") or out.rstrip().endswith("…")
    assert out.rstrip() == "Device Informat…"
    assert cell_len(out) == 16


def test_fit_cells_ellipsis_exact_width_with_cjk():
    from diting.i18n import cell_len, fit_cells
    # Wide glyphs: truncation never splits a CJK character; the output
    # is exactly the target width including the ellipsis.
    out = fit_cells("书房书房书房", 7, ellipsis=True)
    assert "…" in out
    assert cell_len(out) == 7


def test_fit_cells_ellipsis_noop_when_fits():
    from diting.i18n import fit_cells
    assert fit_cells("HID", 16, ellipsis=True) == fit_cells("HID", 16)


# ---------- fix-analyze-output-zh: catalog coverage guard ----------

def test_analyze_and_cli_output_strings_are_translated_in_zh():
    """Audit guard: every literal `t("...")` key in cli.py and analyze.py
    must have a ZH catalog entry — no user-facing output falls through to
    English under `--lang zh`. This is the class the --for-llm bundle
    summary and the cross-session blocks fell into; the test stops it
    from recurring.

    Allowlist: keys whose ZH rendering is intentionally identical to the
    EN source (pure units / acronyms with no Chinese form)."""
    import ast
    from pathlib import Path

    # Keys that are deliberately the same string in both languages.
    allow_identical = {"{n}s"}

    src_dir = Path(__file__).resolve().parents[1] / "src" / "diting"
    paths = [
        *sorted((src_dir / "cli").glob("*.py")),
        *sorted((src_dir / "analysis").glob("*.py")),
    ]
    keys: set[str] = set()
    for p in paths:
        tree = ast.parse(p.read_text("utf-8"))
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Name)
                and node.func.id == "t"
                and node.args
            ):
                try:
                    key = ast.literal_eval(node.args[0])
                except (ValueError, SyntaxError):
                    continue  # dynamic arg, not a literal — skip
                if isinstance(key, str):
                    keys.add(key)

    i18n.set_lang(i18n.ZH)
    missing = sorted(
        k for k in keys
        if k not in allow_identical and i18n.t(k) == k
    )
    assert not missing, (
        "These cli.py / analyze.py t() strings have no ZH translation "
        f"(fall through to English under --lang zh): {missing}"
    )


def test_zh_catalog_has_no_duplicate_keys():
    """Regression guard: `_ZH` in `src/diting/i18n.py` MUST NOT repeat any
    literal dictionary key (Python silently lets the later entry overwrite
    the earlier one, which previously turned `"(none)"` into `"（无参数）"`
    on BLE panels)."""
    import ast
    from pathlib import Path

    i18n_path = Path(__file__).resolve().parents[1] / "src" / "diting" / "i18n.py"
    tree = ast.parse(i18n_path.read_text("utf-8"))
    seen: dict[str, int] = {}
    dups: list[tuple[str, int, int]] = []
    for node in tree.body:
        target_name = None
        value = None
        if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            target_name = node.target.id
            value = node.value
        elif isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            target_name = node.targets[0].id
            value = node.value
        if target_name == "_ZH" and isinstance(value, ast.Dict):
            for key_node in value.keys:
                if key_node is None:
                    continue
                key = ast.literal_eval(key_node)
                if key in seen:
                    dups.append((key, seen[key], key_node.lineno))
                else:
                    seen[key] = key_node.lineno
            break
    assert seen, "failed to locate _ZH dict in src/diting/i18n.py"
    assert not dups, f"Duplicate keys in i18n._ZH: {dups}"


def test_all_src_diting_t_strings_are_translated_in_zh():
    """Full-package AST guard: every literal `t("...")` key in every Python
    module under `src/diting/` MUST exist in `i18n._ZH`."""
    import ast
    from pathlib import Path

    src_dir = Path(__file__).resolve().parents[1] / "src" / "diting"
    missing: list[tuple[str, int, str]] = []
    for path in sorted(src_dir.rglob("*.py")):
        tree = ast.parse(path.read_text("utf-8"))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call) or not node.args:
                continue
            fn = node.func
            name = (
                fn.id if isinstance(fn, ast.Name)
                else (fn.attr if isinstance(fn, ast.Attribute) else None)
            )
            if name != "t":
                continue
            try:
                key = ast.literal_eval(node.args[0])
            except (ValueError, SyntaxError):
                continue
            if isinstance(key, str) and key not in i18n._ZH:
                missing.append((path.name, node.lineno, key))
    assert not missing, (
        f"Literal t() keys missing from i18n._ZH: {missing}"
    )
