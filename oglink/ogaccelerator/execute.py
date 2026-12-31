"""Select acceleration explicitly, one call at a time."""

import logging
from contextvars import ContextVar
from dataclasses import dataclass


@dataclass(frozen=True)
class RunReport:
    """Counts of initial household calls, excluding OG-Core's own retries."""

    accepted: int = 0
    fallback: int = 0
    max_residual: float = 0.0
    reason: str | None = None
    worker_groups: int = 0


_last = ContextVar("ogaccelerator_last_run", default=None)
_log = logging.getLogger(__name__)


def last_run():
    """Return this context's last completed run report, or None on failure."""
    return _last.get()


def runner(p, time_path=True, client=None):
    """Use OG-Core's runner with checked transition household acceleration.

    The public arguments, return value, output files and ownership of the
    optional Dask client are those of ogcore.execute.runner.
    """
    _last.set(None)
    from ogcore import execute

    if not time_path:
        result = execute.runner(p, time_path=False, client=client)
        _last.set(RunReport(reason="steady state only"))
        return result

    from . import _adapter, _households

    reason = _adapter.incompatible() or _households.unsupported(p)
    if not reason and client is not None:
        local = _adapter.fingerprint()
        workers = client.run(_adapter.fingerprint)
        if not workers or any(code != local for code in workers.values()):
            raise RuntimeError(
                "OG-Accelerator and OG-Core must match on all workers"
            )

    if reason:
        _log.warning("Using OG-Core for the full run: %s", reason)
        result = execute.runner(p, time_path=True, client=client)
        _last.set(RunReport(reason=reason))
        return result

    counts = _adapter.Counts()
    run = _adapter.accelerated_runner(counts)
    result = run(p, time_path=True, client=client)
    if not counts.accepted:
        reason = "no accelerated household accepted"
        _log.warning("OG-Accelerator: %s", reason)
    _last.set(
        RunReport(
            counts.accepted,
            counts.fallback,
            counts.maximum,
            reason,
            counts.worker_groups,
        )
    )
    return result
