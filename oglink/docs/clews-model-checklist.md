# What the link needs from a CLEWS model

For whoever builds or calibrates the CLEWS model. The link passes on what CLEWS says, in dollars. It cannot
repair a number that means something else. Each line says what to check in CLEWS, what goes wrong if it is not
right, and who notices.

See what a case has and lacks, without solving anything:

```bash
python -m oglink check --country phl --clews-base <csv folder of the base run> --clews-reform <csv folder of the policy run>
```

One run is enough to check the parts. With two, it also shows who pays for the policy.

Each problem comes with a `fix:` line: the setting to paste into `oglink_countries.json`, the value to enter in CLEWS,
or the command that solves the run again. A country the link already knows needs only what differs:

```json
{"countries": [{"like": "og-phl", "busbar_electricity": ["PHL_POW_ELE"]}]}
```

**Stops** = the link refuses to run. **Warns** = the link prints a `[check]` line before anything is solved.
**You** = nothing in the files shows it; a person has to know.

## What must be there

| Part | Without it |
|---|---|
| Yearly costs (building, upkeep, running), what each supplier makes and uses, and the run's `data.txt` with demand and old equipment | Stops |
| A power sector: suppliers whose code starts with `power_prefix`, and that feed the grid | Stops |
| The grid's electricity: every code in `busbar_electricity`, and together all of homes' grid electricity | Stops |
| A final use named `electricity in homes`, or one demand for all electricity, when the OG model has an electricity industry | Stops |
| At least one final use that `use_map` names | Stops |
| Reported emissions for every gas with a carbon price | Stops |
| `NewCapacity.csv` in the policy run, when the scenario names `incentives` | Stops: solve the run again in MUIOGO |
| A carbon price | That connection is left out, and the link says so |
| Air pollution (PM2.5) from each supplier | The same |
| A discount rate | The same |
| Prices of goods (`CommodityMarginalPrice`) | Warns: suppliers with several goods split their cost by quantity |

## Costs

| In the CLEWS model | If it is not right | Who notices |
|---|---|---|
| Building cost, yearly upkeep and running cost of each plant are three separate, sourced numbers | Money for plants goes to capital, money for running them goes to workers. A wrong split pays the wrong people | You. The link prints the split of the power sector's spending |
| `Discount Rate Idv` is the price of money equipment really pays: return, and tax on profits. `oglink match` sets the rates that fit the OG model, in a copy | CLEWS chooses plants as if money were cheaper or dearer than it is. The link corrects what they cost, not which ones CLEWS chose | Warns when the two prices differ |
| Fuel is an input a plant buys, never part of its running cost | The fuel is counted as wages at home, and twice if the plant also buys it | Warns when a power supplier costs more to run than to build |
| Storage has no cost of its own: the cost sits in the technology that fills it | The link does not read the cost of storage, so the policy would look cheaper | Stops |
| Plants that are built and never run are a reserve the grid really needs | People pay for plants that nobody needs | Warns, and names them |
| Every supplier with a cost makes something that somebody uses | Its cost has nobody to pay it and does not reach the economy | Warns, and names them |
| Rewards and penalties that only steer the solution are known and listed (`not_money`) | The economy receives or pays money that nobody has | Warns when a supplier has a cost below zero |
| Both runs use the same cost per unit, unless the policy is a change in cost | The policy looks dearer or cheaper than it is | Warns, and names the suppliers |
| The dollar year of all costs is written down | Costs are too small or too large by the inflation in between | You. Set `units.deflator` |
| Costs are in the money unit the country's settings name | Everything is 1,000 times too large or too small | Stops when homes would pay over 20 times what their electricity costs, or under a 20th |

## Limits

| In the CLEWS model | If it is not right | Who notices |
|---|---|---|
| Limits on building or use leave room above the demand. They describe what is possible, not the growth of the demand itself | When the economy wants a little more, no plan is possible. In CLEWs-PHL v36, air travel has no room for half a percent more | `oglink loop` stops and names the uses that asked for more |
| A demand is written in one place. A rule (User Defined Constraint) does not repeat it | The link changes one and not the other, and no plan is possible. `PHL_DYNAMIC_BUILT_LAND` repeats the land for homes and towns | You. Give that use the value `not moved by the economy` in `use_map` |

## Codes

| In the CLEWS model | If it is not right | Who notices |
|---|---|---|
| Power plants and lines share the start of their code, and nothing else uses it | Another industry's work is counted as the electricity industry's | Warns when a supplier with a power code makes no electricity for the grid |
| The electricity that plants feed into the grid has its own code, one per grid | The link cannot see where electricity goes | Stops |
| Each final use has its own code: homes' electricity apart from all other electricity | Homes pay for electricity that firms use | Warns when the two models disagree on how much is used outside homes |
| Codes stay the same from one version to the next, or the country's settings follow | A setting points at nothing | Stops when it is the power sector or the grid. Warns for the others |
| Fuel dug at home and fuel bought abroad are different suppliers | Lost mining work at home is counted as fewer imports | You. Name the home ones in `supplier_map` |

## Runs

| In the CLEWS model | If it is not right | Who notices |
|---|---|---|
| The base run and the policy run come from the same version of the model | Differences between versions are read as the policy's effect | Warns on different costs per unit. The rest: you |
| Both runs are the same in the years before the OG model starts: same plants, same vehicles | A policy cannot change the past. People would pay today for plants that were never built | Warns, and names what differs. `oglink match` solves the policy runs again with the base run's past, in a copy |
| Both runs cover the first year of the OG model | There is nothing to compare in the first year | Stops |
| The run's `data.txt` and its result files are kept together | The link cannot read demand and old equipment | Stops |
| The result files hold the yearly cost of building, upkeep and running for every supplier | Costs do not add up to the CLEWS total | Stops when they miss it |

## Questions to settle once per country, and write down

1. Is each plant's yearly upkeep a normal part of its building cost, and is it the same in every version of the
   model? In CLEWs-PHL, onshore wind costs 4.0% of its building cost a year in v36 (32.6 against 825) and 1.3% in
   vIS4C (20.1 against 1,533), for 2050. That alone decides whether a renewables plan needs more capital per
   dollar or not.
2. Does any running cost include fuel? In CLEWs-PHL, hydrogen from natural gas (`PHL_POW_GH2_NG`) has a running
   cost of 10.79 per unit and also buys the gas. If 10.79 includes the gas, it is counted twice.
3. Which suppliers are paid for steering the model? In CLEWs-PHL, four land types (`LNDAGRPHLC01`, `03`, `04`, `08`).
4. Is there a carbon price in each run, and what is it? Who gets the money (`carbon_money`)?
5. Is any technology cheaper to build in the policy run? If somebody pays the builder, name it in `incentives`. If the
   technology itself gets cheaper, leave it.
6. What happened before the OG model's first year (2025)? In CLEWs-PHL the policy runs rewrite 2020 to 2024. The coal phase-out
   builds 7.0 GW more coal plants than the base run in those years in v36, and 4.7 GW more in vIS4C.
7. Which plants give the reserve? In v36 it is hydrogen plants that never run: 7 GW in the base run and 26 GW in the electric
   vehicles run by 2050.
