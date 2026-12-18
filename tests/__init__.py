"""Ağsız birim testleri.

Plugin kökünü `adv_llm` paketi olarak yükler (Hermes loader'ı gibi), böylece
`tools.py`/`providers` içindeki göreli importlar (`from .core import ...`) çalışır.
"""

import importlib.util
import sys
from pathlib import Path

_PKG_NAME = "adv_llm"
ROOT = Path(__file__).resolve().parent.parent


def _load_plugin_package():
    if _PKG_NAME in sys.modules:
        return sys.modules[_PKG_NAME]
    spec = importlib.util.spec_from_file_location(
        _PKG_NAME,
        str(ROOT / "__init__.py"),
        submodule_search_locations=[str(ROOT)],
    )
    mod = importlib.util.module_from_spec(spec)
    sys.modules[_PKG_NAME] = mod
    spec.loader.exec_module(mod)
    return mod


_load_plugin_package()
