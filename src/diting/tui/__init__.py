"""Textual TUI package for diting.

Re-exports the full public and helper surface across the modular TUI
submodules so ``from diting.tui import ...`` and monkeypatching on
``diting.tui`` remain 100% compatible with the historical single-file module.
"""

from __future__ import annotations

import sys
import types

from . import app as _app
from . import detail_modals as _detail_modals
from . import event_formatters as _event_formatters
from . import formatters as _formatters
from . import info_modals as _info_modals
from . import list_panel as _list_panel
from . import panels as _panels
from . import scoring as _scoring
from . import styles as _styles

_SUBMODULES = (
    _scoring,
    _list_panel,
    _styles,
    _formatters,
    _event_formatters,
    _panels,
    _info_modals,
    _detail_modals,
    _app,
)


class _TuiPackage(types.ModuleType):
    def __setattr__(self, name: str, value: object) -> None:
        super().__setattr__(name, value)
        for mod in _SUBMODULES:
            if hasattr(mod, name):
                setattr(mod, name, value)


_pkg = sys.modules[__name__]
_pkg.__class__ = _TuiPackage

for _mod in _SUBMODULES:
    for _name, _val in vars(_mod).items():
        if _name.startswith("__") and _name.endswith("__"):
            continue
        super(_TuiPackage, _pkg).__setattr__(_name, _val)

del _mod, _name, _val, _pkg
