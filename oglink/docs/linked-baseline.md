# A linked baseline, and scenarios on top of it

Two steps. The first is done once for a country. The second is done for every scenario.

```
CLEWS case  --\
               connect -->  linked case  -->  simulate  -->  results and scenario.json
OG baseline --/               ^                  ^
                              |                  |
                  policies made in MUIOGO    a solved reform of the OG model
```

This stands beside `match`, `loop` and `scenario`. They work as before.

## 1. Connect, once for a country

```bash
python -m oglink connect --country phl --case Philippines_v36 --base BASE_RUN --policies COAL_RUN --og-baseline <OUTPUT_BASELINE folder>
```

It copies the case to `Philippines_v36_linked` and, in the copy, makes two things the same in both models:

| What | Whose number is used | Where it is written |
|---|---|---|
| What equipment costs its user (interest, wear, tax) | the economy's | `Discount Rate Idv`, in the scenario all runs share |
| What was built before the OG model starts | the CLEWS base run's | limits on new capacity in those years, in the same scenario |

A policy made later in this case has both without doing anything. The first case does not change. Runs that were solved before are left out
of the linked case, because their results no longer fit. `connect` never writes over a linked case: it holds people's policies.

### Is it calibrated?

Not fully, and `connect` says where not. It prints how much each thing grows in the two baselines. For the Philippines, v36, 2025 to 2050:

| 2 = twice as much | CLEWS | OG |
|---|---|---|
| the power sector, in dollars | 3.2 | 3.1 |
| electricity, all of it | 4.3 | 3.05 |
| electricity in homes | 3.2 | 3.0 |
| farming | 1.4 | 3.1 |

The link sends changes against the baseline, not the baseline itself, so a difference in level mostly drops out. It stays in the *weight* of a
policy: extra dollars in CLEWS are divided by the economy's sales in the same year. That is why the first row is in dollars.

`connect` does not repair a gap. A gap can be real (trucks that change to electricity), and then the other model has to know about it. Or one of
the two has the weaker number.

## 2. Simulate, for every scenario

Make a policy in the linked case in MUIOGO, or solve a reform with the OG model's own script, or both. Then:

```bash
python -m oglink simulate --case Philippines_v36_linked --clews "Coal phase-out" --og <OUTPUT_REFORM folder>
```

- `--clews` takes a run or the name of a scenario. A run without results is solved first.
- Customers pay the extra cost unless `--budget-pays` says otherwise. A carbon price needs `--carbon-money`: who gets it.
- `--dry-run` says what happens in each model and what is missing. It solves nothing.

The two models are then solved in turn until they agree.

### The scenario file

`scenario.json` is written with the results. It holds every value that the policy and the reform change, who pays, the settings, the versions of
everything, and the answer.

```bash
python -m oglink simulate --from scenario.json                     # again: says what is different now, and if the answer is the same
python -m oglink simulate --from scenario.json --clews none        # the same without the CLEWS policy
```

Another option beside `--from` changes that one part. The reform's script is not needed. The linked case is: if its policy no longer has the
values in the file, the run stops and names them.
