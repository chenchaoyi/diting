"""Tests for Wave 3 core deduplication & security/encapsulation helpers."""

from __future__ import annotations

from diting import _helper, update
from diting._net_probes import local_tag, safe_parse_xml
from diting._ble_uuid import normalize_ble_uuid16
from diting.lan import LANInventoryPoller


def test_safe_parse_xml_rejects_xxe_dtd_and_oversized():
    valid = safe_parse_xml(b'<root xmlns="urn:test"><child>ok</child></root>')
    assert valid is not None
    assert local_tag(valid.tag) == "root"
    assert local_tag("plain") == "plain"

    # Rejects DOCTYPE / ENTITY declarations and oversized payloads.
    assert safe_parse_xml(b'<!DOCTYPE foo [<!ENTITY x "y">]><root>&x;</root>') is None
    assert safe_parse_xml(b"<root>ok</root>", max_bytes=5) is None
    assert safe_parse_xml(b"") is None
    assert safe_parse_xml(b"<broken") is None


def test_normalize_ble_uuid16_handles_all_sig_forms_and_rejects_partial_tail():
    assert normalize_ble_uuid16("feaa") == "FEAA"
    assert normalize_ble_uuid16("  0000feaa-0000-1000-8000-00805f9b34fb  ") == "FEAA"
    assert normalize_ble_uuid16("0000fd4400001000800000805f9b34fb") == "FD44"
    # Non-SIG 128-bit UUID that happens to share only the last 12 hex chars must NOT collapse!
    non_sig = "0000feaa-dead-beef-8000-00805f9b34fb"
    assert normalize_ble_uuid16(non_sig) == "0000FEAADEADBEEF800000805F9B34FB"


def test_update_reuses_helper_rosetta_detector():
    assert update._is_rosetta_on_arm64 is _helper._is_rosetta_on_arm64


def test_lan_inventory_poller_snapshot_hosts_returns_shallow_list():
    poller = LANInventoryPoller(connection_provider=lambda: None)
    assert poller.snapshot_hosts() == []
