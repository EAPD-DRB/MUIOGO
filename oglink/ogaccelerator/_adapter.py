"""Call installed OG-Core functions with private, per-run dependencies.

Nothing here assigns to an OG-Core or SciPy module. A private function uses
the installed code object, defaults and closure, with a shallow copy of its
name bindings. Workers construct their own private household loop locally.
"""

from dataclasses import dataclass
from functools import cache
from hashlib import sha256
from inspect import signature
from pathlib import Path
from types import FunctionType, SimpleNamespace

from ogcore import SS, TPI, execute, household, pensions, tax

from . import _household_kernel, _households


def _bind(fn, **overrides):
    bound = FunctionType(
        fn.__code__,
        {**fn.__globals__, **overrides},
        fn.__name__,
        fn.__defaults__,
        fn.__closure__,
    )
    bound.__kwdefaults__ = fn.__kwdefaults__
    return bound


def _reads(fn, name, obj):
    return (
        isinstance(fn, FunctionType)
        and name in fn.__code__.co_names
        and fn.__globals__.get(name) is obj
    )


def _outer():
    if _reads(TPI.run_TPI, "inner_loop", TPI.inner_loop):
        return TPI.run_TPI
    body = getattr(TPI, "_run_TPI", None)
    if _reads(TPI.run_TPI, "_run_TPI", body) and _reads(
        body, "inner_loop", TPI.inner_loop
    ):
        return body
    return None


def incompatible():
    """Test the parts of the host interface used by the adapter."""
    try:
        if not _reads(execute.runner, "TPI", TPI) or _outer() is None:
            return "unknown transition call path"
        inner = TPI.inner_loop
        names = tuple(signature(inner).parameters)
        required = (
            "guesses",
            "outer_loop_vars",
            "initial_values",
            "ubi",
            "j",
            "ind",
            "p",
        )
        if names not in (required, required + ("ss_guesses",)):
            return "unknown household loop arguments"
        if (
            not _reads(inner, "opt", TPI.opt)
            or "root" not in inner.__code__.co_names
            or not _reads(inner, "_banded_jac_for", TPI._banded_jac_for)
            or tuple(signature(TPI._banded_jac_for).parameters)
            != ("fun", "x0", "args", "p", "group")
        ):
            return "unknown household root solver"
        common = "guesses r w p_tilde p_i bq rm tr theta factor ubi j "
        for name, middle in (
            ("firstdoughnutring", ""),
            ("twist_doughnut", "s t etr_params mtrx_params mtry_params "),
        ):
            fn = getattr(TPI, name)
            expected = (common + middle + "initial_b p ndc_rates").split()
            if (
                not _reads(inner, name, fn)
                or list(signature(fn).parameters) != expected
            ):
                return f"unknown {name} interface"
    except (AttributeError, ValueError, TypeError):
        return "unsupported OG-Core interface"
    return None


@cache
def fingerprint():
    """Identify code on a Dask worker even for builds sharing a version."""
    digest = sha256()
    for mod in (
        execute,
        SS,
        TPI,
        household,
        pensions,
        tax,
        _households,
        _household_kernel,
    ):
        digest.update(Path(mod.__file__).read_bytes())
    digest.update(Path(__file__).read_bytes())
    return digest.hexdigest()


@dataclass
class Counts:
    accepted: int = 0
    fallback: int = 0
    maximum: float = 0.0
    worker_groups: int = 0

    def add(self, other):
        self.accepted += other.accepted
        self.fallback += other.fallback
        self.maximum = max(self.maximum, other.maximum)
        self.worker_groups += other.worker_groups


@dataclass
class _Group:
    result: tuple
    counts: Counts


def _group(*args, **kwargs):
    """Run the host's income group, including all original retry paths."""
    p = args[6] if len(args) > 6 else kwargs["p"]
    counts = Counts()
    pending = None

    def jacobian(fun, x0, args, p, group=None):
        # OG-Core probes a dense Jacobian to discover the sparse pattern
        # immediately before each non-scalar root. Only a fallback needs it.
        nonlocal pending
        pending = None
        if fun is TPI.twist_doughnut and len(args) == 19 and args[-2] is p:
            proposal = _households.propose(
                fun, x0, args, p, TPI.MINIMIZER_TOL, scalar=False
            )
            pending = (fun, x0, args, proposal, group)
            if proposal is not None:
                return None
        return TPI._banded_jac_for(fun, x0, args, p, group)

    def root(fun, x0, *positional, **options):
        nonlocal pending
        previous, pending = pending, None
        inputs = options.get("args", ())
        paired = (
            previous is not None
            and previous[0] is fun
            and previous[1] is x0
            and previous[2] is inputs
        )
        # Delegate any new optimizer options or unfamiliar calls unchanged.
        if (
            not positional
            and options.keys() <= {"args", "method", "tol", "jac"}
            and options.get("method") == "hybr"
            and options.get("tol") == TPI.MINIMIZER_TOL
            and len(inputs) >= 2
            and inputs[-2] is p
            and (fun is TPI.firstdoughnutring or fun is TPI.twist_doughnut)
        ):
            if paired:
                candidate = previous[3]
            else:
                candidate = _households.propose(
                    fun,
                    x0,
                    inputs,
                    p,
                    options["tol"],
                    scalar=fun is TPI.firstdoughnutring,
                )
            if candidate is not None:
                counts.accepted += 1
                counts.maximum = max(
                    counts.maximum, float(abs(candidate.fun).max())
                )
                return candidate
        # If a host adds an optimizer option, restore any Jacobian whose
        # construction we deferred before seeing the final call signature.
        if paired and previous[3] is not None and options.get("jac") is None:
            options["jac"] = TPI._banded_jac_for(
                fun, x0, inputs, p, previous[4]
            )
        counts.fallback += 1
        return TPI.opt.root(fun, x0, *positional, **options)

    optimizer = SimpleNamespace(**{**vars(TPI.opt), "root": root})
    loop = _bind(TPI.inner_loop, opt=optimizer, _banded_jac_for=jacobian)
    return _Group(loop(*args, **kwargs), counts)


class _Client:
    """Send an importable task to Dask and collect its counts on the driver."""

    def __init__(self, client, local, unpack):
        self._client = client
        self._local = local
        self._unpack = unpack

    def __getattr__(self, name):
        return getattr(self._client, name)

    def submit(self, fn, *args, **kwargs):
        task = _group if fn is self._local else fn
        return self._client.submit(task, *args, **kwargs)

    def gather(self, *args, **kwargs):
        results = self._client.gather(*args, **kwargs)
        if (
            isinstance(results, list)
            and results
            and isinstance(results[0], _Group)
        ):
            for item in results:
                item.counts.worker_groups += 1
            return [self._unpack(item) for item in results]
        return results


def accelerated_runner(counts):
    """Preserve the original runner, steady state, output and TPI wrapper."""

    def unpack(group):
        counts.add(group.counts)
        return group.result

    def local(*args, **kwargs):
        return unpack(_group(*args, **kwargs))

    outer = _outer()
    transition = _bind(outer, inner_loop=local)
    if outer is not TPI.run_TPI:
        transition = _bind(TPI.run_TPI, _run_TPI=transition)

    def run_tpi(p, client=None):
        if client is not None:
            client = _Client(client, local, unpack)
        return transition(p, client=client)

    module = SimpleNamespace(**{**vars(TPI), "run_TPI": run_tpi})
    return _bind(execute.runner, TPI=module)
