"""
psall/logging/logger.py
=======================
Lightweight structured logger for PSALL.

Verbosity is controlled at two levels:

    Global  : verbose=True/False  or  level="info"/"warning"/etc.
    Module  : per-module overrides via modules={"solver": True, ...}

Known modules
-------------
    solver   individual solver output (solve, summary)
    market   offer/bid tables, settlement, LMP tables
    ssm      small signal analysis, mode report
    plot     graph/plot actions
    io       file load/save confirmations
    case     case validation and summary

Usage
-----
    from psall.logging.logger import configure, get_logger

    # configure once at startup
    log = configure(verbose=True)
    log = configure(verbose=False, modules={"solver": True})
    log = configure(level="warning")

    # use anywhere
    log.section("DC POWER FLOW")
    log.sub("Bus results")
    log.info("Solved in 3 ms",        module="solver")
    log.warn("Branch 7 at 98%")       # always shown
    log.error("Solver failed")        # always shown
"""

from __future__ import annotations

import sys
from enum import IntEnum
from typing import Optional


class Level(IntEnum):
    DEBUG   = 0
    INFO    = 1
    WARNING = 2
    ERROR   = 3
    QUIET   = 4


_LEVEL_MAP = {
    "debug"  : Level.DEBUG,
    "info"   : Level.INFO,
    "warning": Level.WARNING,
    "warn"   : Level.WARNING,
    "error"  : Level.ERROR,
    "quiet"  : Level.QUIET,
}

_KNOWN_MODULES = {"solver", "market", "ssm", "plot", "io", "case"}


class PSALLLogger:

    def __init__(
        self,
        verbose: bool = True,
        level: Optional[str] = None,
        modules: Optional[dict] = None,
        width: int = 68,
    ):
        if level is not None:
            key = level.lower().strip()
            if key not in _LEVEL_MAP:
                raise ValueError(
                    f"Unknown log level {level!r}. "
                    f"Choose from: {list(_LEVEL_MAP)}"
                )
            self._level = _LEVEL_MAP[key]
        else:
            self._level = Level.INFO if verbose else Level.WARNING

        self._module_flags: dict[str, bool] = {}
        if modules:
            for k, v in modules.items():
                if k not in _KNOWN_MODULES:
                    raise ValueError(
                        f"Unknown module {k!r}. "
                        f"Known: {sorted(_KNOWN_MODULES)}"
                    )
                self._module_flags[k] = bool(v)

        self._width = width

    # ------------------------------------------------------------------ #
    # PUBLIC API
    # ------------------------------------------------------------------ #

    def section(self, title: str, module: Optional[str] = None) -> None:
        """Full-width section header."""
        if self._should_print(Level.INFO, module):
            print()
            print("=" * self._width)
            print(f"  {title}")
            print("=" * self._width)

    def sub(self, title: str, module: Optional[str] = None) -> None:
        """Sub-section header."""
        if self._should_print(Level.INFO, module):
            print()
            print(f"  ── {title}")
            print("  " + "─" * (self._width - 4))

    def info(self, msg: str, module: Optional[str] = None) -> None:
        """Informational line — gated by level and module flags."""
        if self._should_print(Level.INFO, module):
            print(msg)

    def debug(self, msg: str, module: Optional[str] = None) -> None:
        """Debug line — only shown at DEBUG level."""
        if self._should_print(Level.DEBUG, module):
            print(f"[DEBUG] {msg}", file=sys.stderr)

    def warn(self, msg: str) -> None:
        """Warning — always shown unless QUIET."""
        if self._level < Level.QUIET:
            print(f"[WARN]  {msg}", file=sys.stderr)

    def error(self, msg: str) -> None:
        """Error — always shown."""
        print(f"[ERROR] {msg}", file=sys.stderr)

    def blank(self, module: Optional[str] = None) -> None:
        if self._should_print(Level.INFO, module):
            print()

    def rule(self, char: str = "-", module: Optional[str] = None) -> None:
        if self._should_print(Level.INFO, module):
            print("  " + char * (self._width - 4))

    # ------------------------------------------------------------------ #
    # CONTEXT MANAGER
    # ------------------------------------------------------------------ #

    def silence(self, module: str):
        """Temporarily suppress a module's output."""
        return _ModuleSilencer(self, module)

    # ------------------------------------------------------------------ #
    # RUNTIME CONTROL
    # ------------------------------------------------------------------ #

    @property
    def is_verbose(self) -> bool:
        return self._level <= Level.INFO

    def set_module(self, module: str, enabled: bool) -> None:
        if module not in _KNOWN_MODULES:
            raise ValueError(f"Unknown module {module!r}")
        self._module_flags[module] = enabled

    def set_level(self, level: str) -> None:
        key = level.lower().strip()
        if key not in _LEVEL_MAP:
            raise ValueError(f"Unknown level {level!r}")
        self._level = _LEVEL_MAP[key]

    def enable(self, *modules: str) -> None:
        """Enable one or more modules by name."""
        for m in modules:
            self.set_module(m, True)

    def disable(self, *modules: str) -> None:
        """Disable one or more modules by name."""
        for m in modules:
            self.set_module(m, False)

    # ------------------------------------------------------------------ #
    # INTERNAL
    # ------------------------------------------------------------------ #

    def _should_print(self, msg_level: Level, module: Optional[str]) -> bool:
        if self._level >= Level.QUIET:
            return False
        if msg_level >= Level.WARNING:
            return True
        if module and module in self._module_flags:
            return self._module_flags[module]
        return self._level <= msg_level


class _ModuleSilencer:
    def __init__(self, logger: PSALLLogger, module: str):
        self._log    = logger
        self._module = module
        self._prev   = logger._module_flags.get(module)

    def __enter__(self):
        self._log._module_flags[self._module] = False
        return self._log

    def __exit__(self, *_):
        if self._prev is None:
            self._log._module_flags.pop(self._module, None)
        else:
            self._log._module_flags[self._module] = self._prev


# ---------------------------------------------------------------------------
# Process-level default logger
# ---------------------------------------------------------------------------

_default: Optional[PSALLLogger] = None


def get_logger() -> PSALLLogger:
    """Return the process-level default logger (creates one if needed)."""
    global _default
    if _default is None:
        _default = PSALLLogger(verbose=True)
    return _default


def configure(
    verbose: bool = True,
    level: Optional[str] = None,
    modules: Optional[dict] = None,
    width: int = 68,
) -> PSALLLogger:
    """
    Configure the process-level default logger.

    Call once at startup — all runners pick it up automatically.

    Parameters
    ----------
    verbose : bool
        True = INFO and above (default).
        False = WARNING and above only.
    level : str, optional
        "debug" | "info" | "warning" | "error" | "quiet"
        Overrides verbose when set.
    modules : dict, optional
        Per-module overrides: {"solver": True, "market": False, ...}
        Known modules: solver, market, ssm, plot, io, case
    width : int
        Column width for section headers (default 68).

    Examples
    --------
    >>> from psall.logging.logger import configure
    >>> log = configure()                               # all output on
    >>> log = configure(verbose=False)                  # warnings/errors only
    >>> log = configure(verbose=False, modules={"solver": True})  # solver on, rest off
    >>> log = configure(level="quiet")                  # suppress everything
    >>> log.disable("market", "io")                     # turn off at runtime
    >>> log.enable("market")                            # turn back on
    """
    global _default
    _default = PSALLLogger(verbose=verbose, level=level, modules=modules, width=width)
    return _default