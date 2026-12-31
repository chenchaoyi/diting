"""Core behavioral & regression tests for `outage_log.py`, `weekly_report.py`,
and `cli/outages_cmd.py`."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from diting import weekly_report
from diting.cli.outages_cmd import _run_outages
from diting.outage_log import OutageRecord, OutageStore, OutageTracker


def test_cross_midnight_outage_splits_downtime_and_score_across_both_calendar_days(
    tmp_path: Path,
) -> None:
    """Regression guard (Bug 1): an overnight outage spanning `23:30` Day 1 to
    `02:30` Day 2 must attribute `30m` (`1800s`) to Day 1 AND `150m` (`9000s`)
    to Day 2 instead of leaving Day 2 at `0s` / `100/100`."""
    tz = ZoneInfo("Asia/Shanghai")
    now_local = datetime(2026, 12, 30, 12, 0, 0, tzinfo=tz)
    outage_file = tmp_path / "outages.jsonl"
    store = OutageStore(outage_file)
    store.append(
        OutageRecord(
            started_at="2026-12-28T23:30:00+08:00",
            ended_at="2026-12-29T02:30:00+08:00",
            duration_s=10800.0,
            target="wan",
            cause="loss_burst",
            ssid="HomeFiber",
            gateway_ip="192.168.1.1",
            peak_loss_pct=100.0,
        )
    )
    logs_dir = tmp_path / "logs"
    logs_dir.mkdir()
    (logs_dir / "daemon-events.jsonl").write_text(
        json.dumps({"ts": "2026-12-24T00:00:00+08:00", "type": "session_meta"}) + "\n",
        encoding="utf-8",
    )

    rep = weekly_report.build_weekly_report(
        days=7.0,
        now=now_local,
        outage_store=store,
        logs_dirs=[logs_dir],
        familiarity_path=tmp_path / "fam.json",
    )
    by_date = {b["date"]: b for b in rep["daily_buckets"]}
    day1 = by_date["2026-12-28"]
    day2 = by_date["2026-12-29"]

    assert day1["downtime_s"] == pytest.approx(1800.0, abs=1.0)
    assert day1["outages"] == 1
    assert day1["score"] < 90

    assert day2["downtime_s"] == pytest.approx(9000.0, abs=1.0)
    assert day2["outages"] == 1
    assert day2["score"] < 60


def test_outage_store_read_recent_includes_window_straddling_outage(
    tmp_path: Path,
) -> None:
    """Regression guard (Bug 2): `OutageStore.read_recent(days=7)` must retain an
    outage that started before the 7-day cutoff and recovered inside the window
    (`started < cutoff < ended`), matching `summarize_outages`'s cutoff clamping."""
    now = datetime(2026, 12, 30, 12, 0, 0, tzinfo=timezone.utc)
    store = OutageStore(tmp_path / "outages.jsonl")
    # Ended 8 days ago -> excluded
    store.append(
        OutageRecord(
            started_at=(now - timedelta(days=8, hours=2)).isoformat(),
            ended_at=(now - timedelta(days=8)).isoformat(),
            duration_s=7200.0,
            target="wan",
            cause="loss_burst",
            peak_loss_pct=100.0,
        )
    )
    # Started 7d + 1h ago, ended 6d + 23h ago -> straddles cutoff by 1 hour!
    store.append(
        OutageRecord(
            started_at=(now - timedelta(days=7, hours=1)).isoformat(),
            ended_at=(now - timedelta(days=6, hours=23)).isoformat(),
            duration_s=7200.0,
            target="wan",
            cause="loss_burst",
            peak_loss_pct=100.0,
        )
    )

    recent = store.read_recent(days=7.0, now=now)
    assert len(recent) == 1
    assert recent[0].duration_s == 7200.0


def test_weekly_report_large_jsonl_tail_preserves_header_span_and_utf8_and_rotated_backup(
    tmp_path: Path,
) -> None:
    """When `daemon-events.jsonl` exceeds `_MAX_LOG_TAIL_BYTES` (2 MiB) and a
    seek lands mid-UTF-8 multibyte character, `_read_recent_log_events_with_span`
    still preserves the header `earliest_utc` and merges `.jsonl.1` backups."""
    tz = ZoneInfo("Asia/Shanghai")
    now_local = datetime(2026, 12, 30, 12, 0, 0, tzinfo=tz)
    logs_dir = tmp_path / "logs"
    logs_dir.mkdir()

    # `.jsonl.1` rotated backup from 5 days ago with 1 spike
    backup = logs_dir / "daemon-events.jsonl.1"
    backup.write_text(
        json.dumps({"ts": "2026-12-24T09:00:00+08:00", "type": "session_meta"})
        + "\n"
        + json.dumps(
            {
                "ts": "2026-12-25T10:00:00+08:00",
                "type": "latency_spike",
                "target": "wan",
                "rtt_ms": 310.0,
            }
        )
        + "\n",
        encoding="utf-8",
    )

    # Active `> 2 MiB` JSONL whose tail seek splits multi-byte CJK filler
    active = logs_dir / "daemon-events.jsonl"
    header = (
        json.dumps({"ts": "2026-12-26T08:00:00+08:00", "type": "session_meta"}) + "\n"
    ).encode("utf-8")
    filler_line = (
        json.dumps(
            {
                "ts": "2026-12-27T08:00:00+08:00",
                "type": "ble_device_seen",
                "name": "办公室传感器" * 40,
            },
            ensure_ascii=False,
        )
        + "\n"
    ).encode("utf-8")
    repeats = (2_200_000 // len(filler_line)) + 2
    tail_spike = (
        json.dumps(
            {
                "ts": "2026-12-30T10:30:00+08:00",
                "type": "latency_spike",
                "target": "wan",
                "rtt_ms": 280.0,
            }
        )
        + "\n"
    ).encode("utf-8")
    with active.open("wb") as fh:
        fh.write(header)
        for _ in range(repeats):
            fh.write(filler_line)
        fh.write(tail_spike)
    assert active.stat().st_size > 2_100_000

    rep = weekly_report.build_weekly_report(
        days=7.0,
        now=now_local,
        outage_store=OutageStore(tmp_path / "outages.jsonl"),
        logs_dirs=[logs_dir],
        familiarity_path=tmp_path / "fam.json",
    )
    assert rep["telemetry"]["latency_spikes"] == 2
    # 2026-12-24 from `.jsonl.1` marks all buckets from Dec 24 onward as monitored.
    by_date = {b["date"]: b for b in rep["daily_buckets"]}
    assert by_date["2026-12-24"]["monitored"] is True
    assert by_date["2026-12-25"]["spikes"] == 1
    assert by_date["2026-12-30"]["spikes"] == 1


def test_outage_tracker_ntp_backward_clock_step_and_dst_transition_buckets(
    tmp_path: Path,
) -> None:
    """`OutageTracker` clamps negative wall-clock duration to `0.0` on backward
    NTP jumps, and `build_weekly_report` handles 23h/25h IANA DST calendar days."""
    mono = {"t": 100.0}
    wall = {"t": 1_800_000_000.0}
    tracker = OutageTracker(
        OutageStore(tmp_path / "ntp-outages.jsonl"),
        loss_threshold=2,
        monotonic=lambda: mono["t"],
        wall_clock=lambda: wall["t"],
    )
    t0 = datetime(2026, 11, 1, 12, 0, 10, tzinfo=timezone.utc)
    for step in range(2):
        mono["t"] += 1.0
        wall["t"] += 1.0
        tracker.observe_sample(
            target="wan",
            lost=True,
            ts=t0 + timedelta(seconds=step),
            target_ip="1.1.1.1",
        )
    assert tracker.active_targets == ("wan",)
    # Simulate a 3-second backward NTP wall-clock adjustment on recovery sample
    mono["t"] += 1.0
    wall["t"] -= 3.0
    rec = tracker.observe_sample(
        target="wan",
        lost=False,
        ts=t0 - timedelta(seconds=2),
        target_ip="1.1.1.1",
    )
    assert rec is not None
    assert rec.duration_s >= 0.0

    # US Fall-Back DST week (`America/Los_Angeles`, 2026-11-01 has 25 hours)
    la_tz = ZoneInfo("America/Los_Angeles")
    dst_now = datetime(2026, 11, 3, 12, 0, 0, tzinfo=la_tz)
    rep = weekly_report.build_weekly_report(
        days=7.0,
        now=dst_now,
        outage_store=OutageStore(tmp_path / "empty-outages.jsonl"),
        logs_dirs=[],
        familiarity_path=tmp_path / "fam.json",
    )
    assert len(rep["daily_buckets"]) == 7
    assert rep["daily_buckets"][-3]["date"] == "2026-11-01"


def test_outages_cli_human_json_and_invalid_args(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Exercises `diting outages` `--help`, empty human output, populated human &
    `--json` output, missing `--days`, and unknown flags."""
    outage_file = tmp_path / "cli-outages.jsonl"
    monkeypatch.setenv("DITING_OUTAGE_LOG", str(outage_file))

    _run_outages(["--help"])
    assert "outages" in capsys.readouterr().out.lower()

    _run_outages([])
    empty_out = capsys.readouterr().out
    assert "0" in empty_out

    now = datetime.now(timezone.utc)
    OutageStore(outage_file).append(
        OutageRecord(
            started_at=(now - timedelta(minutes=5)).isoformat(),
            ended_at=(now - timedelta(minutes=4)).isoformat(),
            duration_s=60.0,
            target="wan",
            cause="loss_burst",
            ssid="OfficeNet",
            peak_loss_pct=100.0,
        )
    )

    _run_outages(["--days", "1"])
    human = capsys.readouterr().out
    assert "OfficeNet" in human
    assert "60.0s" in human

    _run_outages(["--days", "1", "--json"])
    parsed = json.loads(capsys.readouterr().out)
    assert parsed["count"] == 1
    assert parsed["total_downtime_s"] == pytest.approx(60.0, abs=0.5)

    for bad_args in (["--days"], ["--bogus"]):
        with pytest.raises(SystemExit) as exc:
            _run_outages([*bad_args, "--json"])
        assert exc.value.code == 2
        err_obj = json.loads(capsys.readouterr().err)
        assert err_obj["code"] == 2
        assert "error" in err_obj
