"""The page that shows a demand loop while it runs (loop.py).

``loop.html`` holds everything it needs and asks nothing of the network. While the loop runs it reads ``loop_data.js`` beside
it every second or so; at the end the data goes into the page itself, so the page can be sent to somebody or opened later.
"""
from __future__ import annotations

import contextlib
import json
import math
import os
import threading
import time
from pathlib import Path

TEMPLATE = Path(__file__).with_name("data") / "loop_page.html"
HOLD = "/*DATA*/null"


def _plain(x):
    """The same data without numbers a browser cannot read (nan, inf)."""
    if isinstance(x, dict):
        return {k: _plain(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [_plain(v) for v in x]
    return None if isinstance(x, float) and not math.isfinite(x) else x


class Page:
    def __init__(self, folder, **about):
        self.folder, self.path = Path(folder), Path(folder) / "loop.html"
        self.folder.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self.state = {**about, "started": time.time(), "step": None, "step_started": time.time(), "live": {}, "took": {},
                      "rounds": [], "outcome": None, "message": None, "after": None}
        self._write()
        self._write_page()

    # --- what the loop tells it -----------------------------------------------------------------------------

    def start_round(self, number):
        with self._lock:
            self.state["rounds"].append({"round": number, "done": False, "cells": {}})
        self.step("read")

    def step(self, name):
        """One of: read, economy, compare, clews."""
        with self._lock:
            now, s = time.time(), self.state
            if s["step"]:
                s["took"][s["step"]] = now - s["step_started"]
            s.update(step=name, step_started=now, live={})
        self._write()

    def cells(self, new):
        """What the connections sent this round: {row: {"path": [[year, value], ..]} or {"off": reason}}. Shown at once."""
        with self._lock:
            self.state["rounds"][-1]["cells"].update({k: v for k, v in new.items() if v})
        self._write()

    def end_round(self, **found):
        """gap: % the economy wants more (or less) than CLEWS plans to supply, where they differ most; use and year: where."""
        with self._lock:
            self.state["rounds"][-1].update(found, done=True)
        self._write()

    def then(self, words):
        """What the run still does after the models agree, or None."""
        with self._lock:
            self.state["after"] = words
        self._write()
        self._write_page()

    def finish(self, outcome, message, after=None):
        with self._lock:
            self.state.update(outcome=outcome, message=message, after=after or None, live={})
        self._write()
        self._write_page()

    @contextlib.contextmanager
    def watch(self, look):
        """While the block runs, ask ``look`` once a second how far it is ({"stage": words, "part": 0 to 1})."""
        end = threading.Event()

        def follow():
            while not end.wait(1.0):
                self._look(look)
        thread = threading.Thread(target=follow, daemon=True)
        thread.start()
        try:
            yield
        finally:
            end.set()
            thread.join(timeout=10)
            self._look(look)

    # --- inside ---------------------------------------------------------------------------------------------

    def _look(self, look):
        try:
            seen = look()
        except Exception as exc:  # noqa: BLE001 -- the page is a help; it must never stop a solve
            seen = {"trouble": f"{type(exc).__name__}: {exc}"}
        with self._lock:
            if seen.get("part") and self.state["step"] == "read":
                self.step("economy")
            self.state["live"] = seen
        self._write()

    def _json(self) -> str:
        with self._lock:
            return json.dumps(_plain({**self.state, "updated": time.time()}), allow_nan=False).replace("<", "\\u003c")

    def _write(self):
        self._put(self.folder / "loop_data.js", f"oglinkLoop({self._json()});\n")

    def _write_page(self):
        text = TEMPLATE.read_text(encoding="utf-8")
        assert text.count(HOLD) == 1
        self._put(self.path, text.replace(HOLD, self._json()))

    def _put(self, path, text):
        new = path.with_suffix(path.suffix + ".new")
        with self._lock:
            new.write_text(text, encoding="utf-8")
            for _ in range(5):                              # Windows refuses while a browser reads the old file
                try:
                    return os.replace(new, path)
                except PermissionError:
                    time.sleep(0.1)
