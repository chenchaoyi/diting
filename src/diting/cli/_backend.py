"""Lazy loader for ``MacOSWiFiBackend``.

Avoids importing PyObjC / CoreWLAN when running offline CLI commands
(``--help``, ``--version``, ``capabilities``, ``analyze``, ``companion``,
``capture``, ``update``) while still allowing tests to monkeypatch
``diting.cli.MacOSWiFiBackend``.
"""

from __future__ import annotations

from typing import Any

# Overridden by tests via ``monkeypatch.setattr(cli, 'MacOSWiFiBackend', ...)``.
MacOSWiFiBackend: Any = None


def get_wifi_backend() -> Any:
    if MacOSWiFiBackend is not None:
        return MacOSWiFiBackend
    from ..macos_backend import MacOSWiFiBackend as _RealBackend

    return _RealBackend
