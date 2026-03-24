"""Compatibility shim for standard library `logging` while exposing the
pipeline `logger` instance.

This module intentionally lives at `cleaner/logging.py` to preserve any
existing internal imports like `from logging import logger` used in the
project. It proxies the real stdlib `logging` implementation and also
exposes the pipeline `logger` (from `cleaner.logger`) as `logger` so
existing imports continue to work.
"""
from __future__ import annotations

import importlib.util
import sys
import sysconfig
from pathlib import Path

# Load the real stdlib `logging` module from the standard library path
_stdlib_logging = None
try:
    stdlib_dir = Path(sysconfig.get_paths()['stdlib'])
    stdlib_logging_path = stdlib_dir / 'logging.py'
    if stdlib_logging_path.exists():
        spec = importlib.util.spec_from_file_location('_stdlib_logging', str(stdlib_logging_path))
        _stdlib_logging = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(_stdlib_logging)  # type: ignore
    else:
        # Fallback to normal import if file not found (platforms where logging is a package)
        import logging as _logging
        _stdlib_logging = _logging
except Exception:
    import logging as _logging
    _stdlib_logging = _logging

# Re-export stdlib logging names into this module namespace
for _name in dir(_stdlib_logging):
    if _name.startswith('__'):
        continue
    globals()[_name] = getattr(_stdlib_logging, _name)

# Also try to import the pipeline `logger` instance from our new module
try:
    # package-style import works when running as a package
    from .logger import logger as pipeline_logger  # type: ignore
except Exception:
    try:
        # script-style import (when running files directly)
        from logger import logger as pipeline_logger  # type: ignore
    except Exception:
        pipeline_logger = None

# Expose pipeline logger as `logger` so `from logging import logger` works
logger = pipeline_logger
