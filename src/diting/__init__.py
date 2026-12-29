"""diting — macOS terminal listening post for Wi-Fi, BLE, link health.

`__version__` is sourced lazily from `pyproject.toml` via
`importlib.metadata` so the CLI's `--version` flag, the TUI's title
bar, and the package's dist-info all agree without us hand-
maintaining a duplicate constant — and without paying the
`importlib.metadata` import / dist-info scan cost on commands that
never read `__version__`.
"""
from __future__ import annotations

__all__ = ["__version__"]


def __getattr__(name: str) -> str:
    if name == "__version__":
        from importlib.metadata import PackageNotFoundError, version as _pkg_version

        try:
            ver = _pkg_version("diting")
        except PackageNotFoundError:
            ver = "0+unknown"
        globals()["__version__"] = ver
        return ver
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
