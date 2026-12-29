"""Build a frozen, standalone ``diting`` binary via PyInstaller.

Produces ``dist/diting/diting`` containing the Python interpreter
plus every runtime dep (Textual, pyobjc bridges, zeroconf, PyYAML)
so end users don't need Python on their machine. The output of this
script is the ``bin/diting`` half of the release tarball; the
Swift helper bundle is packaged alongside by
``scripts/package_release.sh``.

Run via:

    uv run --group release python scripts/build_frozen.py

Output:
    dist/diting/                   # PyInstaller --onedir layout
    └── diting                     # entry-point binary
    ├── _internal/
    │   └── ...                    # Python stdlib + deps + ObjC frameworks
    └── ...

The ``--onedir`` layout (vs ``--onefile``) trades a slightly bigger
directory tree for a much faster first-run (no extraction to
/tmp), which matters because every Textual repaint goes through
the frozen ``site-packages``.

PyInstaller is intentionally not a runtime dependency — it lives
in the ``release`` dependency-group in pyproject.toml, brought in
only when this script (or CI) runs.
"""
from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[1]
DIST_DIR = REPO_ROOT / "dist"
BUILD_DIR = REPO_ROOT / "build"


def _check_pyinstaller_available() -> None:
    """Hard-fail with a useful message if PyInstaller isn't installed.

    Catches the common "I forgot to install the release group" case
    so the user sees a clear pointer instead of an opaque
    ModuleNotFoundError mid-build.
    """
    try:
        import PyInstaller  # noqa: F401
    except ImportError:
        sys.stderr.write(
            "PyInstaller is not installed.\n"
            "Install the release dependency group with:\n"
            "    uv sync --group release\n"
        )
        sys.exit(1)


def _clean_previous_build() -> None:
    """Wipe stale dist/ + build/ so the next run produces a clean
    artefact. PyInstaller updates in place but stray files from a
    previous build (e.g. a renamed entry point) hang around and
    bloat the tarball."""
    for d in (DIST_DIR, BUILD_DIR):
        if d.is_dir():
            shutil.rmtree(d)


def main() -> None:
    _check_pyinstaller_available()
    _clean_previous_build()

    cmd = _pyinstaller_cmd()

    # Invoke PyInstaller; let its output stream straight to our
    # stdout/stderr so build progress shows up live in CI logs.
    subprocess.run(cmd, check=True, cwd=REPO_ROOT)

    binary = DIST_DIR / "diting" / "diting"
    if not binary.is_file():
        sys.stderr.write(
            f"Build finished but {binary} is missing.\n"
            "Check PyInstaller output above for hidden errors.\n"
        )
        sys.exit(2)

    print(f"\nbuilt: {binary}")
    print(f"size: {binary.stat().st_size / (1024 * 1024):.1f} MB (entry binary only)")
    print(
        "Bundle this directory (dist/diting/) as `bin/` inside the "
        "release tarball; see scripts/package_release.sh."
    )


def _pyinstaller_cmd() -> list[str]:
    """The PyInstaller invocation as an argv list.

    Extracted so a unit test can assert the lazy-imported native deps
    (notably PyNaCl's `_cffi_backend`) stay collected without running a
    full frozen build in CI.
    """
    return [
        sys.executable, "-m", "PyInstaller",
        "--noconfirm",
        "--clean",
        "--onedir",
        # Single binary name `diting` (no .app, no version suffix).
        "--name", "diting",
        # No console window stays attached on macOS — Textual takes
        # over the terminal it was launched from. (`--windowed` would
        # break that.)
        "--console",
        # pyobjc lazy-loads ObjC framework bridges via per-framework
        # packages; PyInstaller's static analysis misses them.
        # --collect-all takes importable Python package names (NOT PyPI
        # distribution names like pyobjc_core / pyobjc_framework_*) so
        # each bridge .so and bundled `.bridgesupport` travels with us.
        "--collect-all", "objc",
        "--collect-all", "Cocoa",
        "--collect-all", "Foundation",
        "--collect-all", "CoreWLAN",
        "--collect-all", "SystemConfiguration",
        # Textual ships TCSS theme files + the Rich console as data
        # files; --collect-all is the safest way to keep both.
        "--collect-all", "textual",
        "--collect-all", "rich",
        # zeroconf uses ifaddr's bundled wheels; collect-all keeps
        # them.
        "--collect-all", "zeroconf",
        "--collect-all", "ifaddr",
        # PyNaCl (companion-bridge secretbox) is LAZY-imported — only
        # `diting companion pair` / pressing `k` / a paired sink touches
        # `nacl.secret`. PyInstaller's static analysis starts at the entry
        # stub and never reaches it, so without this it ships no `nacl`,
        # no bundled libsodium, and — fatally — no `_cffi_backend` (the C
        # extension PyNaCl's cffi binding loads via a runtime
        # `import _cffi_backend`). The frozen binary then crashed with
        # `ModuleNotFoundError: No module named '_cffi_backend'` the moment
        # the companion screen (`k`) opened. collect-all walks nacl's
        # `_sodium` ext + libsodium dylib + the cffi package; the explicit
        # hidden-import pulls the backend module cffi loads dynamically.
        "--collect-all", "nacl",
        "--collect-all", "cffi",
        "--hidden-import", "_cffi_backend",
        # `diting.cli` lazy-loads subcommand modules via `importlib.import_module`
        # for fast startup; PyInstaller's static analyzer misses dynamic imports
        # and transitive lazy deps (`yaml`, `segno`). Collect the entire `diting`
        # package tree and those lazy third-party packages explicitly.
        "--collect-submodules", "diting",
        "--collect-all", "yaml",
        "--collect-all", "segno",
        # Ship the bundled OUI / service-type / Bonjour-category
        # data files. They live under src/diting/data/ and are read
        # via importlib.resources at runtime.
        "--add-data", f"{REPO_ROOT / 'src' / 'diting' / 'data'}:diting/data",
        # Ship the `diting` package's own dist-info so
        # `importlib.metadata.version("diting")` can resolve at
        # runtime. Without this, the frozen binary's __version__
        # falls back to "0+unknown" (which is what v1.0.9 shipped:
        # `diting --version` printed `diting 0+unknown` and the TUI
        # title rendered `diting v0+unknown`). PyInstaller does not
        # copy a package's metadata by default — only modules and
        # data files referenced by static analysis.
        "--copy-metadata", "diting",
        # PyInstaller needs to know where to find the `diting`
        # package since the entry stub imports it. Pointing
        # --paths at src/ lets the analyzer walk the package
        # tree.
        "--paths", str(REPO_ROOT / "src"),
        # Strip debug symbols from binaries. Knocks ~6 MB off a
        # release build at no runtime cost.
        "--strip",
        # Entry stub that imports `diting.cli:main` rather than
        # PyInstaller-compiling `cli.py` directly. Compiling cli.py
        # as a top-level script breaks `from .x import y` relative
        # imports inside the package.
        str(REPO_ROOT / "scripts" / "frozen_entry.py"),
    ]


if __name__ == "__main__":
    main()
