"""Canonical config/state paths and private atomic file I/O.

User-owned configuration and runtime state default to ``~/.config/diting/``
(respecting ``DITING_CONFIG_DIR`` and ``XDG_CONFIG_HOME``) so running
``diting`` from an arbitrary working directory never pollutes that directory
with git-ignored secret or telemetry files.

Backward compatibility: when an explicit per-file env override is unset and
the ``~/.config/diting/<filename>`` file does not yet exist,
:func:`resolve_user_file` transparently falls back to an existing
``./<filename>`` in the current working directory. New files are always
created under ``~/.config/diting/``.
"""

from __future__ import annotations

import os
import tempfile
from pathlib import Path
from typing import IO

_PRIVATE_DIR_NAMES = frozenset({"diting", ".diting", "sessions", "captures"})


def config_dir() -> Path:
    """Return the user config/state directory (default ``~/.config/diting``).

    Precedence:
    1. ``DITING_CONFIG_DIR`` (explicit override)
    2. ``$XDG_CONFIG_HOME/diting``
    3. ``~/.config/diting``
    """
    override = os.environ.get("DITING_CONFIG_DIR")
    if override:
        return Path(override).expanduser()
    xdg = os.environ.get("XDG_CONFIG_HOME")
    if xdg:
        return Path(xdg).expanduser() / "diting"
    return Path.home() / ".config" / "diting"


def resolve_user_file(
    filename: str,
    *,
    env_var: str,
    legacy_cwd_fallback: bool = True,
) -> Path:
    """Resolve a user config/state file path.

    Precedence:
    1. Explicit ``env_var`` (if set and non-empty).
    2. ``config_dir() / filename`` (if it exists).
    3. Existing ``./<filename>`` in CWD (legacy fallback when ``legacy_cwd_fallback``
       is True and the config-dir file does not exist yet).
    4. ``config_dir() / filename`` (for newly created files).
    """
    override = os.environ.get(env_var)
    if override:
        return Path(override).expanduser()
    preferred = config_dir() / filename
    if preferred.exists():
        return preferred
    if legacy_cwd_fallback:
        legacy = Path(filename)
        if legacy.exists():
            return legacy
    return preferred


def ensure_private_dir(path: Path, *, mode: int = 0o700) -> Path:
    """Ensure ``path`` exists and tighten its permissions to ``mode``."""
    path.mkdir(parents=True, exist_ok=True)
    try:
        path.chmod(mode)
    except OSError:
        pass
    return path


def atomic_write_text(
    path: Path,
    text: str,
    *,
    mode: int = 0o600,
    dir_mode: int | None = 0o700,
) -> Path:
    """Atomically write UTF-8 ``text`` to ``path`` with ``mode`` permissions.

    Uses a unique temporary file in ``path.parent``, applies ``fchmod(mode)``
    BEFORE writing any payload bytes (preventing a transient world-readable
    window), fsyncs, and replaces ``path`` via ``os.replace``.
    """
    parent = path.parent
    parent_existed = parent.exists()
    parent.mkdir(parents=True, exist_ok=True)
    if dir_mode is not None and (
        not parent_existed or parent.name in _PRIVATE_DIR_NAMES
    ):
        try:
            parent.chmod(dir_mode)
        except OSError:
            pass

    fd, tmp_name = tempfile.mkstemp(
        dir=os.fspath(parent),
        prefix=f".{path.name}.",
        suffix=".tmp",
    )
    try:
        try:
            os.fchmod(fd, mode)
        except OSError:
            pass
        with os.fdopen(fd, "wb") as fh:
            fh.write(text.encode("utf-8"))
            fh.flush()
            try:
                os.fsync(fh.fileno())
            except OSError:
                pass
        os.replace(tmp_name, path)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise
    return path


def open_private_append(path: str | Path, *, mode: int = 0o600) -> IO[str]:
    """Open ``path`` in line-buffered UTF-8 append mode with ``mode`` permissions.

    Creates the file with ``mode`` atomically via ``os.open`` and tightens
    existing files via ``fchmod`` so capture logs are never world-readable.
    """
    fd = os.open(
        os.fspath(path),
        os.O_WRONLY | os.O_CREAT | os.O_APPEND,
        mode,
    )
    try:
        try:
            os.fchmod(fd, mode)
        except OSError:
            pass
        return os.fdopen(fd, "a", buffering=1, encoding="utf-8")
    except BaseException:
        os.close(fd)
        raise
