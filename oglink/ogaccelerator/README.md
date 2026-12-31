# The accelerator

OG-Core solves the choices of every household again and again on the way to the long run. This package solves
the same problems faster, and checks each answer against OG-Core's own equations. An answer that does not pass
goes back to OG-Core. A model or an OG-Core version it does not know is solved by OG-Core alone.

MUIOGO uses it for every transition path: the economy pages (`API/Classes/OGCore/ogc_worker.py`) and the link
(`oglink/oglink/og_runner.py`). Nothing is installed in the economy model's environment. A model needs OG-Core
0.25.4 or later to use it.

Each run says what happened. `accepted` counts the problems solved here, `fallback` those solved by OG-Core, and
`reason` says why it was not used. It is in the run's `run_status.json` (economy pages) or `solve.log` (link).

Version 0.1.0rc1. Its licence is CC0 1.0 (`LICENSE`).
