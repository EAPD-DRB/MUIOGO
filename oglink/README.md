# oglink — MUIOGO's OG-CLEWS linker

Joins a CLEWS case and an OG-Core country model. CLEWS finds the cheapest way to serve every use of
energy, land and water; OG-Core works out how people, firms and the government react. The linker carries
costs, power plants, air pollution and carbon payments from CLEWS to the economy, sends demand and
interest rates back, and repeats this until the two agree.

- What passes between the models, and the known limits: [docs/connections.md](docs/connections.md)
- What a CLEWS case needs: [docs/clews-model-checklist.md](docs/clews-model-checklist.md)

## How it runs

The linker is part of MUIOGO and needs no separate installation. It runs with MUIOGO's own Python, as
a separate process: MUIOGO's web app never imports it. The linker in turn launches each OG country
model in that model's own environment and gives it this folder's source for the length of the run.
Nothing is installed into the country model's environment.

`GET /oglink/status?deep=1` reports whether the linker can run and lists the OG country models it can
see. It reads them from MUIOGO's installed-model register, so a model installed from MUIOGO's OG tab
appears without extra steps.

## Use

Three commands, from this folder with MUIOGO's Python and with the app running. They need an OG country
model with several industries and a solved OG baseline.

```bash
# 1. Can this case and this OG model work together, and what to do first? Solves nothing.
python -m oglink preflight --country phl --case "<case>" --base "<base run>" --policy "<policy run>" --og-baseline <OUTPUT_BASELINE folder>
# 2. Once for a country: a copy of the case that fits the OG baseline.
python -m oglink connect --country phl --case "<case>" --base "<base run>" --policies "<policy run>" --og-baseline <OUTPUT_BASELINE folder>
# 3. Every scenario: a CLEWS policy, a reform of the OG model, or both.
python -m oglink simulate --case "<case>_linked" --clews "<policy>"
# 4. All of them side by side, and the figures and tables of one.
python -m oglink scenarios
python -m oglink results "<scenario>"
```

MUIOGO's *Linked* page runs the same commands. Guides: [docs/preflight.md](docs/preflight.md),
[docs/linked-baseline.md](docs/linked-baseline.md) and [docs/scenarios.md](docs/scenarios.md).
The app is expected at `http://127.0.0.1:5000`; use `--muiogo-url` for another address.

One pass, without going back to CLEWS:

- **From MUIOGO:** a case with `<case>/oglink/hook.json` runs the linker after each CLEWS solve and
  records the OG result with the case.
- **By hand**, from this folder with MUIOGO's Python:
  `python -m oglink run coupled --country phl --clews-base <base csv dir> --clews-reform <reform csv dir> --out <dir>`.
  Add `--og-baseline <folder>` to start from a solved OG baseline (a country example's
  `OUTPUT_BASELINE`, or a MUIOGO OG run), so the OG model is used exactly as its owner built it;
  without it the linker builds a baseline from the country's files. The linker's adjustable settings
  and how to change them are described in `DATA.md`.

## Apply demand feedback to CLEWS by hand

`simulate` does this by itself. To do one step at a time:

After the forward run, build and inspect its absolute demand patch:

```bash
python -m oglink writeback --run ./runs/coupled --country phl \
  --case "<case>" --base-caserun "<reform run>" --dry-run
```

Remove `--dry-run` to post the patch to the running app at `http://127.0.0.1:5000`.
Use `--muiogo-url` for another address. The app copies the case before applying and solving;
the linker writes only `clews_patch.json` in the OG run directory. This command performs one
reverse pass; it does not start an iterative coupling loop.

`--base-caserun` names the caserun to **clone**, which must be the forward manifest's CLEWS
**reform** caserun. This preserves the policies that produced the macroeconomic response.
It defaults to `$OGLINK_CLEWS_REFORM_RUN`; `--case` defaults to `$OGLINK_CLEWS_CASE`.
The CLI reads `oglink_manifest.json` and checks its country, UN code and absolute reform path.
It also checks feedback region, source fuel, activity driver and index against the configured
country and recorded concordance. Relative or unidentified legacy manifests must be corrected
from their verified provenance before use. Matching paths establish identity, not freshness:
this command does not verify retained source/result hashes or detect edits made later in place.

Demand is scaled after resolving parameter defaults and active scenarios in the caserun's stored
order. Null cells inherit; explicit zeros override. Changes are written into the last active
scenario so later layers cannot hide them. `--scenario`, when given, must name that final layer.
No forecast-year overlap is an error. Valid unchanged feedback returns successfully without a
request, case copy or solve.

For a custom country, pass the same `--countries <file>` used by the forward run. Configure
`demand_commodity` as the load-carrying final-demand code. The feedback's `CLEWS_FUEL` is checked
against `electricity_fuel`, the source/price-facing code; these codes can differ. The bundled
Philippines mapping is `PHL_HOU_ELE` to `PHL_HOU_ELEF`. The current MUIOGO exporter supports
writeback for region `RE1`. Feedback accepts one series using the recorded energy concordance;
an unrecorded index override is rejected.

`--with-emissions-penalty` also applies the validated `EmissionsPenalty.csv` for the configured
region/species. Unchanged penalties are suppressed against effective case values. Interest rates
are set together with the demand of a `coupled` run. An experiment that sends only the price of electricity
has no rates by technology, so its discount rate is recorded under `deferred` and not applied.
Demand and emissions feedback CSVs retain full floating-point precision for subsequent model input.

## Tests

MUIOGO's checks on GitHub run the linker's tests on Linux and on Windows. From this folder, with MUIOGO's Python: `python -m pytest`

From the repository root, run `PYTHONPATH=oglink .venv/bin/python -m pytest oglink/tests`
for linker tests and `.venv/bin/python -m pytest tests/test_oglink_writeback.py` for CLI/HTTP/export
integration. The integration tests use temporary cases and stub the optimizer. Their matrix
check runs `glpsol --check` only and skips when GLPK is unavailable.

## Changing the linker

Open a pull request in MUIOGO, as for any other file. The maintainer of the linker (`marcelolafleur`) brings
your change into the repository where it is developed (`ogclews-link`, private), so the next release keeps
it. Each release is a copy of one commit of that repository, and `SYNCED_FROM` names it. Nobody else needs
access to it: everything that runs and everything that tests it is in this folder.
