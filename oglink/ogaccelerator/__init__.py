"""Opt-in transition acceleration for the installed OG-Core."""

from .execute import last_run, runner

__version__ = "0.1.0rc1"
__all__ = ["Specifications", "last_run", "runner"]


def __getattr__(name):
    if name == "Specifications":
        from ogcore.parameters import Specifications

        return Specifications
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
