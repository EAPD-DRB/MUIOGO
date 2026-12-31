"""What a reform of the OG model changes: the settings that differ from its baseline, as text that gives back the same numbers.

A researcher makes a reform with a script and solves it. OG-Core saves the model of each run (``model_params.pkl``), so the
settings the script changed are the ones that differ between the two saved models. Kept this way, a reform can be put under
the link's own changes, written into a scenario file, and used again without the script. Needs numpy only: the OG side finds
the changes, both sides read them.
"""
from __future__ import annotations

import json

import numpy as np

# about the run, not about the economy
RUN_ONLY = ("baseline", "baseline_dir", "output_base", "num_workers", "guid", "sel")


def _pack(v):
    """A setting as text. The last row of a table is written once when it holds for all years after it."""
    if isinstance(v, np.ndarray):
        if v.dtype.kind not in "fiub":
            raise TypeError(f"a table of {v.dtype}")
        n = len(v) if v.ndim else 0
        while n > 1 and np.array_equal(v[n - 1], v[n - 2], equal_nan=v.dtype.kind == "f"):
            n -= 1
        return {"rows": v[:n].tolist(), "in_all": len(v)} if v.ndim and v.size else {"value": v.tolist(), "shape": list(v.shape)}
    if isinstance(v, np.generic):
        return v.item()
    if v is None or isinstance(v, (bool, int, float, str)):
        return v
    if isinstance(v, (list, tuple)):
        return {"list": [_pack(x) for x in v]}
    if isinstance(v, dict) and all(isinstance(k, str) for k in v):
        return {"dict": {k: _pack(x) for k, x in v.items()}}
    raise TypeError(type(v).__name__)


def _unpack(x):
    if not isinstance(x, dict):
        return x
    if "list" in x:
        return [_unpack(v) for v in x["list"]]
    if "dict" in x:
        return {k: _unpack(v) for k, v in x["dict"].items()}
    if "rows" in x:
        rows = np.asarray(x["rows"])
        return np.concatenate([rows, np.repeat(rows[-1:], x["in_all"] - len(rows), axis=0)])
    return np.asarray(x["value"]).reshape(x["shape"])


def _same(a, b) -> bool:
    if isinstance(a, (list, tuple)) and isinstance(b, (list, tuple)):
        return len(a) == len(b) and all(_same(x, y) for x, y in zip(a, b))
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(_same(a[k], b[k]) for k in a)
    try:
        x, y = np.asarray(a), np.asarray(b)
        return x.shape == y.shape and bool(np.array_equal(x, y, equal_nan=x.dtype.kind == "f" and y.dtype.kind == "f"))
    except (TypeError, ValueError):
        return False


def between(baseline, reform) -> dict:
    """{setting: its value in the reform, as text} for all settings of the baseline's model that the reform changed. What OG-Core
    adds to a model while it solves is not a setting: the baseline does not have it."""
    out, lost = {}, []
    for name, before in vars(baseline).items():
        if name.startswith("_") or name in RUN_ONLY or not hasattr(reform, name):
            continue
        after = getattr(reform, name)
        if _same(before, after):
            continue
        try:
            text = json.loads(json.dumps(_pack(after)))
        except TypeError as e:
            lost.append(f"{name} ({e})")
            continue
        if not _same(_unpack(text), after):
            lost.append(name)
        out[name] = text
    if lost:
        raise ValueError(f"the reform changes settings that cannot be written down: {', '.join(lost)}")
    return dict(sorted(out.items()))


def put(model, changes: dict):
    """Set the changes on a model that has the baseline's settings."""
    for name, text in changes.items():
        if not hasattr(model, name):
            raise ValueError(f"this OG model has no setting named {name!r}")
        value, now = _unpack(text), getattr(model, name)
        if isinstance(now, (np.ndarray, np.generic)):       # as the model keeps it: 0 in a table of numbers is 0.0
            value = np.asarray(value, dtype=np.result_type(np.asarray(now).dtype, np.asarray(value).dtype))
            value = value[()] if isinstance(now, np.generic) else value
        setattr(model, name, value)
    model.__dict__.pop("_e_long_cache", None)               # OG-Core's copy of e over a life; e may have changed
    return model
