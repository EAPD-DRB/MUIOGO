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

Not fully, and `connect` says where not. It prints how much each thing grows in the two baselines and changes neither, because a gap can have three
causes: a real difference (trucks that change to another fuel), a weak number in CLEWS, or a weak number in the economy. Only a person can say which.

The link sends *changes* against the baseline, so a difference in level mostly drops out. It stays in the weight of a plan: the plan's extra dollars are
divided by what the economy's industry sells in the same year.

### Which gaps matter for which plan

For the Philippines, v36, 2050 against 2025:

| | CLEWS | Economy | Matters for | What it does to the answer | Who repairs it |
|---|---|---|---|---|---|
| The power sector, in dollars | 3.2x | 3.1x | plans for power | nothing, they agree | nobody |
| All electricity | 4.3x | 3.05x | nothing by itself | the difference is cooking and hydrogen for vehicles, a choice of the CLEWS plan | whoever keeps the CLEWS case: is that plan meant? |
| Farming | 1.4x | 3.1x | plans for food, land and water | the plan's cost falls on a farm sector that is too large, so prices rise too little | the economy model: people spend a smaller part of their money on food as they get richer, and OG-PHL keeps that part fixed |
| Manufacturing | 1.5x | 3.1x | plans for industry's fuel and efficiency | the same, for industry | first check: energy for each unit of output may really fall this fast |
| Number of people | 1.27x | 1.15x | plans for food and land | CLEWS grows food for too many people | the CLEWS case: use the United Nations' newest projection |

So plans for power stand on firm ground. Read a plan for food, land or water as a direction, not as a size, until farming and people are repaired.
For another country, `preflight` and `connect` print the same comparison.

## 2. Simulate, for every scenario

Make a policy in the linked case in MUIOGO, or solve a reform with the OG model's own script, or both. Then:

```bash
python -m oglink simulate --case Philippines_v36_linked --clews "Coal phase-out" --og <OUTPUT_REFORM folder>
```

- `--clews` takes a run or the name of a scenario. A run without results, or one that was changed since it was solved, is solved first.
- Customers pay the extra cost unless `--budget-pays` says otherwise. A carbon price needs `--carbon-money`: who gets it.
- `--dry-run` says what happens in each model, what is missing, and which runs would be solved again. It solves nothing.

The two models are then solved in turn until they agree.

### The scenario file

`scenario.json` is written with the results. It holds every value that the policy and the reform change, who pays, the settings, the versions of
everything, and the answer. How to find, compare and share scenarios: [scenarios.md](scenarios.md).

```bash
python -m oglink simulate --from scenario.json                     # again: says what is different now, and if the answer is the same
python -m oglink simulate --from scenario.json --clews none        # the same without the CLEWS policy
```

Another option beside `--from` changes that one part. The reform's script is not needed. The linked case is: if its policy no longer has the
values in the file, the run stops and names them.
