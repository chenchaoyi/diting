"""Backward-compatible facade for :mod:`diting.analysis`.

All implementation lives under ``src/diting/analysis/``; this module
re-exports the full public and internal surface and forwards attribute
writes (such as ``monkeypatch.setattr(diting.analyze, ...)``) to the
owning submodule.
"""

from __future__ import annotations

import sys as _sys
import types as _types

from . import analysis as _analysis
from .analysis import *  # noqa: F401, F403
from .analysis import _SUBMODULES, __all__  # noqa: F401


class _AnalyzeFacade(_types.ModuleType):
    def __setattr__(self, name: str, value: object) -> None:
        super().__setattr__(name, value)
        for mod in _SUBMODULES:
            if hasattr(mod, name):
                setattr(mod, name, value)
        if hasattr(_analysis, name):
            setattr(_analysis, name, value)


_sys.modules[__name__].__class__ = _AnalyzeFacade
