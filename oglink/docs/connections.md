# The connections between CLEWS and OG-Core

CLEWS finds the cheapest way to serve every final use of energy, land and water. OG-Core works out how
people, firms and the government react. Nine connections join them. Six go into the economy, three go back.
In pictures, with an example of each: [the nine connections, one by one](the-nine-connections.md).

![Map of the nine connections between CLEWS and OG-Core: what crosses, and what it changes on the other side](figures/how-clews-and-og-core-connect.svg)

| | Connection | From → to | What it says | What moves in the other model | Function |
|---|---|---|---|---|---|
| 1 | Cost of supply | CLEWS → economy | Each final use costs more or less to serve | productivity `Z` of the industry behind that use | `connections.service_costs` |
| 2 | Power plant spending | CLEWS → economy | More power plants, less fuel | fixed sales `fixed_exports` of the electricity industry and of home suppliers | `connections.power_build` |
| 3 | Capital intensity | CLEWS → economy | Money for building power plants, or for running them | capital shares by year `gamma`, `gamma_g`, with `Z` | `connections.power_capital` |
| 4 | Interest rate | economy → CLEWS | What savers earn, and what equipment must earn | `DiscountRate`, `DiscountRateIdv` | `connections.emit_interest_rate` |
| 5 | Production | economy → CLEWS | What industries produce: every use but electricity in homes | `SpecifiedAnnualDemand`, `AccumulatedAnnualDemand` | `connections.emit_demand` |
| 6 | Consumption | economy → CLEWS | What households buy: electricity in homes | the same two | `connections.emit_demand` |
| 7 | Air pollution | CLEWS → economy | Cleaner air | death rates, and output per worker by age `e` | `channels.health` |
| 8 | Carbon price | CLEWS → economy | A price on carbon, set in CLEWS | tax on the goods that contain the carbon `tau_c`; the money goes where the scenario says | `connections.carbon_payments` |
| 9 | Subsidies | CLEWS → economy | Who pays: customers or the public budget | tax on the goods that hold the cost `tau_c`; the budget finds the money where the scenario says | `connections.who_pays` |

`oglink simulate` uses all of them. 5 and 6 are one function, so the check before a run (`oglink preflight`) shows them as one line. 8 acts when CLEWS has a carbon price, 9 when the scenario names a part for the budget. What the link needs from a CLEWS model: `clews-model-checklist.md`.

## The rule for money

**A dollar that leaves CLEWS arrives in OG-Core.** Three steps make that hold for any pair of models.

1. *Follow every dollar.* Each CLEWS supplier passes its yearly cost on to whoever uses its product, in
   proportion to how much they take, down to the final uses. The parts add up to the change in cost that CLEWS
   itself reports. (`oglink/clews_costs.py`)
2. *Name the industry behind each use.* The country's `use_map` does that.
3. *Divide dollars by dollars.* The extra cost is compared with that industry's sales, both in dollars of the
   same year. The units of either model drop out.

Every run writes what was sent and what arrived to its record. They must match to the last digit.

## What each connection assumes

**1. Cost of supply.** The industry needs the extra dollars of machines and workers for the same output, and its price rises by
extra dollars / the industry's sales. Nobody collects this money: it is a real cost, not a tax. Homes'
electricity sets the rise in the electricity industry. What that industry carries to its other customers is taken
off the other uses, in proportion to the electricity inside them, so nothing is counted twice.

**2. Power plant spending.** A policy can add 9 billion of plants and save 6 billion of fuel. Connection 1 only sees the
3 billion difference. This connection makes the electricity industry grow by the 9 billion. The fuel no longer
bought abroad needs fewer exports to pay for it, so other exports fall by the same amount; fuel no longer dug at
home takes sales from the industry named in `supplier_map`. No income is added. It needs an OG model that keeps
trade by industry (`trade_by_industry`). Without that it is skipped, and the log says so.

**3. Capital intensity.** CLEWS says how much of the power sector's extra spending pays for plants and lines and how
much runs them. The first goes to the owners of capital, the second to workers. The industry's shares then change by
year. Its size and its price stay as connections 1 and 2 left them.

*How connections 1 to 3 set an industry.* A baseline industry pays its capital, its workers and, in OG-Core, its use of
public works (roads, ports). The connections add dollars to the first two and none to the third, because CLEWS builds
no roads. The new shares are the new bills divided by their sum. Productivity `Z` is then set so that, at the baseline's
wage and interest rate, the industry pays exactly those bills for exactly that output. The result does not depend on
the unit of labour or capital. Workers keep at least 5% of an industry's income; the link stops if they would not.

*What a plant costs a year.* CLEWS spreads a plant's price over its life with its own interest rate. The link charges all
equipment, in both CLEWS runs, at the economy's price of money instead: the return OG-Core's investors ask, the wear and
the tax on profits, as equal yearly payments over the plant's life. Otherwise the economy would build fewer plants than
CLEWS does. `oglink match` gives CLEWS the same price, so that it also chooses its plants with it. The link prints both prices
(by technology in `clews_inputs/PlantRatesForBothRuns.csv`), and how today's
power sector compares in the two models. A plant kept in reserve that never runs is part of the price of the electricity
it could make.

**4 to 6. Back to CLEWS.** Demand = the CLEWS *base* run's demand × (policy / baseline). For electricity in homes the ratio is what
households buy (6). For every other use, cooking fuel and private cars too, it is the output of the industry behind it (5). Both are
totals, so a change in population moves them.
CLEWS has two interest rates, and each gets the base run's rate + a change of its own. `DiscountRateIdv` sets what a plant
costs a year: it follows what firms pay for equipment, by the life of each technology. `DiscountRate` weighs the years: it
follows what savers earn. Both messages start from the base run, so a second round replaces the first. What an industry sells because CLEWS ordered it (connection 2) is not
counted as new demand.

**7. Air pollution.** Energy's share of the country's fine dust sets how much the health burden moves. Power, industry and homes each count as one source,
whatever they burn. Fewer deaths change the
population; fewer sick days change output per worker. Only the change in deaths is applied, to the baseline's own
people, so the population adds up in every year.

**8. Carbon price.** The payment is read from the CLEWS run, use by use, and lands on whoever buys what contains the carbon:

- electricity in homes: the electricity people buy;
- fuel homes burn themselves, for cooking or in their own cars (`home_fuels`): the good they buy it as;
- carbon of firms: the goods with that industry's output inside, by how much of it each good holds. Imports are not charged.

Part of what firms make is sold to the government, to firms that build, and abroad. OG-Core has no tax on an industry's
sales, so that part of the payment is spread evenly over what people buy. The run says how large it is (Philippines,
v36: 23% in 2025). It is not a cost to the country: the same dollars go where `carbon_money` says (see "Who pays, and who
gets the money"). The real cost of cutting carbon is already in connection 1.

**9. Subsidies: who pays.** A dearer plan uses the same machines, fuel and workers whoever pays for them; connections 1 to 3 carry that
and do not change. Here only money moves. Without a choice, customers pay all of it. The budget can pay in two ways:

- `budget_pays`: a percentage of the extra cost of the uses a name stands for, taken together, read from CLEWS each year. In
  a year in which they cost less, the saving stays with the customers.
- `incentives`: suppliers that are cheaper to build in the policy run because somebody pays the builder. CLEWS then builds more
  of them. The machine still costs the country its full price, so connection 1 counts it at the base run's price and the
  budget pays the difference, over the life of the plant. Without this setting the link reads the lower price as a cheaper
  machine, which is right for a technology that improves and wrong for a subsidy.

The money comes off the bills of whoever buys the use, with the sales tax on it, and the budget finds the same dollars where
`budget_money` says. OG-Core's investment tax credit is not used: the electricity industry would hold more plants than the
CLEWS plan builds.

After the last CLEWS year, the average of its last five years holds.

## Who pays, and who gets the money

These go in the `economy` part of a scenario file, or in the `scenario` of a countries entry. The link stops when money changes hands and the scenario does not say between whom.

| Setting | Meaning |
|---|---|
| `budget_pays` | `{"electricity in homes": 50}`: the budget pays 50% of what homes' electricity costs more. Other names: `"everything"`, or the start of a final use's code. The longest name wins |
| `incentives` | starts of the codes of suppliers whose lower building cost in the policy run is paid by the budget |
| `budget_money` | where the budget finds that money |
| `carbon_money` | where the carbon payments go |

The last two take one of these, or a mix:

| Choice | What moves in the OG model |
|---|---|
| `"transfers"` | the country's own transfers. Who receives them follows the OG model |
| `"equal amount per adult"` | the same amount for every adult. It needs an OG-Core that holds the split of transfers (`eta`) by year |
| `"tax on purchases"` | one tax rate on everything people buy |
| `"public services"` | what the government spends on services |
| `"public works"` | public investment |
| `"borrowing"` | nothing at first, so debt moves. Later the OG model's own debt rule changes public services to bring debt back |

A mix is written with its parts in percent. They add up to 100; rounding is fine (33, 33, 33). With a real gap the link stops, and never shares out the rest: `"carbon_money": {"equal amount per adult": 60, "public works":
40}`.

After the run the link prints, for each, what CLEWS counted, what moved on people's bills and what moved through the budget.

## What a new country gives

These go in `oglink_countries.json` (copy `oglink_countries.example.json`). To change only a few settings of a country
the link knows, write `"like": "og-phl"` and what differs. Tables such as `use_map` are added to, code by code; other
values are replaced.

| Setting | Meaning | If it is left out |
|---|---|---|
| `gdp_musd` | GDP in the OG model's first year, in million dollars | the run stops |
| `power_prefix`, `public_power_markers` | how the codes of power plants, and of lines, start or contain | the run stops without the first |
| `busbar_electricity` | the codes of electricity on the grid | the run stops. If the codes named belong to another version of the case, the link uses this case's own and says so |
| `use_map` | for each final use, or the start of its code: an OG industry, a list of industries, `"electricity in homes"`, `"whole economy"`, or `"not moved by the economy"` (its demand stays as CLEWS has it, such as land for a growing population) | that use falls on the whole economy, and the log names it |
| `supplier_map` | suppliers other than power plants whose work is done at home, and by which industry | they count as bought abroad |
| `home_fuels` | final uses whose fuel homes burn themselves, and the OG good they buy it as | their carbon is charged like the carbon of firms, and the log says so |
| `not_money` | suppliers whose CLEWS cost only steers the solution and is paid by nobody | every cost counts as money |
| `units.deflator` | dollars of the OG model's first year per CLEWS dollar | 1 |

If the CLEWS case has one demand for *all* electricity, and not one for homes, name the electricity industry for it
instead of `"electricity in homes"`. The link compares the two models and says when this looks wrong.

The longest matching start of a code wins. An industry name the OG model does not have stops the run and lists the
names it does have.

Before anything is solved, the link prints who pays, the suppliers whose cost changes most and who does their
work, and `[check]` notes on things a person should look at: a reward (a negative cost), a supplier whose cost
assumption differs between the two CLEWS runs, a final use with no industry, homes that pay less than their
electricity costs.

## What a CLEWS case needs

Models of different countries hold different things. `python -m oglink check` reads a case and lists what is missing,
without solving. The link does the same at the start of every run. It stops when a part is missing that every
connection stands on, leaves out a connection whose own part is missing, and says which. The full list:
`clews-model-checklist.md`.

## Is a run valid?

| When | What is checked | If it fails |
|---|---|---|
| Before the solve | CLEWS has the parts. Costs by use add up to the CLEWS total. The two models count money the same way | Nothing is solved |
| While sending | Every dollar that leaves CLEWS arrives at an industry. No industry is asked for more than it can hold | Nothing is solved |
| After the solve | The model used the technology the link sent, in every industry and year. Workers get their share. The model's accounts close. Every dollar reached capital or workers | The run is marked not valid, in the log and in the manifest, and the command ends with an error |

After the solve the link also prints the price of electricity: what CLEWS asked for, what the model gave, and why they
differ. The difference is the economy at work: wages and interest rates move, and people buy less of what is dearer.
For the Philippines in 2050 (v36, renewables case), CLEWS asks for 5.62% and the model gives 5.39%.

These checks show that the link did its work. They do not show that the CLEWS model or the OG model describes the
country well.

## What an OG model needs

| The OG model has | What works |
|---|---|
| one industry | nothing: the link refuses it, before anything is solved |
| several industries, none of them electricity alone | 1, 5 and 6 (homes' electricity on the whole economy), 4, 7, 8, 9 |
| several industries, electricity on its own | also: homes' electricity as its own good |
| and trade by industry | also 2 |
| and capital shares by year (`gamma` by year and industry) | also 3, and exact prices in 1 and 2 |

## What goes into CLEWS

These commands work through MUIOGO on a copy of the case. The case itself is not changed.

**Before the coupled run: `oglink match`.** Two things must be the same in both models, and neither is part of a policy.

1. *What equipment costs its user.* CLEWS chooses plants with its own interest rate (`Discount Rate Idv`). Every run gets the
   rate at which it charges what the OG baseline pays, by the life of each technology.
2. *The years before the OG model starts.* A policy cannot change them, so the policy run builds then what the base run built.

```
python -m oglink match --country phl --case <case> --base-caserun <base run> --policy-caserun <policy run> [<another>]
```

It solves the base run first, then each policy run beside it in the copy, checks both points in the results, and prints the
folders to use for the coupled run. A policy that has its own `Discount Rate Idv` keeps it: cheap money can be the policy.

**After the coupled run: `oglink writeback`.** It sets the new demand (connections 5 and 6) and both interest rates (connection 4) in
the policy's own scenario and solves again. When the policy run's demand or rates already differ from the base run's, it stops
and asks which one is meant:

- `--demand replace`: use the number the link wrote (the difference is an earlier round of this feedback).
- `--demand scale`: keep the policy's own demand and rates, and add the economy's change to them.

**Until both agree: `oglink loop`.** One coupled run leaves a gap: CLEWS planned for the old demand, and the economy now wants
another. The loop repeats the coupled run with a new CLEWS plan each time, until the two demands meet.

```
python -m oglink loop --country phl --case <case> --base-caserun <base run> --policy-caserun <policy run>
```

- One round: read the CLEWS plan, solve the economy, compare the two demands, make a new CLEWS plan. All years at once. Both
  base runs are solved once and never change.
- Every new plan starts from the policy run as you made it. Each round replaces the one before; nothing adds up.
- It has settled when no final use's demand is more than 1% off in any year (`--close-enough`), and no interest rate more than
  0.1 of a point. It makes at most six rounds (`--rounds`), and stops earlier when two rounds in a row bring the models no closer.
- A final use that is within the goal in every year keeps the demand of the plan. It needs no change, and CLEWS often has no room for
  one: limits on aircraft, for example, are set to the growth of the original demand.
- When CLEWS has no plan at all for the new demand, MUIOGO sees it in a few seconds and does not start the solver. The loop stops and
  names the uses that asked for more.
- `--start-plan <csv folder>` begins with another CLEWS result of the policy, for example the last one of a loop that stopped.
- The final answer is a pair: the economy of the last round and the CLEWS plan it was solved with. `loop.json` names both.
- `loop.html` in the output folder shows the rounds while they run: how far apart the models are, what each connection carries by
  year (one shade of blue for each round), and which connections are off and why. It needs no internet and no other program.

**What does each channel add? `oglink run coupled --each-channel`.** The normal run comes first. Then the economy is solved again with one
channel, with two, and so on. A step minus the step before is what its channel adds, so the parts add up to the full run.

- It takes up to five more solves. A step that changes nothing in this scenario, such as a carbon price that CLEWS does not have, is not solved.
- A part depends on the order: each channel is measured on top of the ones above it in the table.
- The two channels that go back to CLEWS are not in the table. They act on the next CLEWS run.
- `each_channel/each_channel.csv` has every year. A step that does not solve is named, and the next row then holds both parts.

**One scenario file: `oglink scenario`.** A scenario is a policy in CLEWS and an answer to who pays for it. One file holds both, and one
command does all of the above:

```json
{
  "name": "Coal phase-out, homes protected",
  "country": "phl",
  "clews": {
    "case": "Philippines_v36",
    "base_run": "BASE_V36_POWER_GAS_HISTORY",
    "policy_run": "COAL_PHASEOUT_V36_POWER_GAS_HISTORY",
    "carbon_price": "none"
  },
  "economy": {
    "budget_pays": {"electricity in homes": 50},
    "budget_money": "transfers",
    "incentives": "none",
    "carbon_money": "none"
  }
}
```

```
python -m oglink scenario check <file>
python -m oglink scenario run <file> [--each-channel]
```

- `check` solves nothing. It says in sentences what happens in each model, and names everything that is missing or does not fit, with its fix.
- `run` checks, then does `match`, then `loop`. The folder with the scenario's name holds the file, every round and the answer.
- Every line must be there, also when the answer is `"none"`. The four money choices are those of "Who pays, and who gets the money"; the file's
  choices replace those of the countries file, which keeps what describes the country.
- The policy itself is made in MUIOGO. Only the carbon price can be written here, in dollars a ton: `{"2026": 10, "2040": 60}`. Between two
  years it follows a straight line, before the first it is zero, and after the last it stays. The link writes it in the policy's scenario in a
  copy. A policy that is only a carbon price needs a policy run with a scenario of its own in MUIOGO, which may be empty.
- When the policy run also has another demand, its own interest rates or cheaper equipment, the link asks if that is on purpose. If so, add to
  `clews`: `"part_of_the_policy": ["demand"]` (or `"interest rates"`, `"cheaper equipment"`).
- Scenarios with the same CLEWS part and the same OG baseline share one matched copy, so a second answer to "who pays" does not solve CLEWS for
  it again. A change in the case makes a new copy.

A normal `oglink run` stays one pass. It says so when demand is more than 1% off, with the command that repeats it.

`match`, `writeback`, `loop` and `scenario run` need a MUIOGO whose `/oglink/applyPatch` accepts interest rates, can add a run to a copy and takes the
first carbon price of a case. An older one stops and says so.
An older one also starts the solver on a case without a solution, and that solve may not end.

## Known limits

- A new power plant is charged as yearly payments over its life, as CLEWS counts it, not as one bill in the year it
  is built.
- Without capital shares by year, an industry that grows gets dearer than CLEWS says, because public works do not grow
  with it. In the Philippine renewables case (vIS4C) electricity's price rose 9.6% in 2050 where CLEWS says 6.6%.
- Connection 3 covers power plants and lines. Vehicles, stoves and factory equipment arrive with the usual split
  between capital and workers of the industry behind them.
- Where the dollar year of a CLEWS case is not stated, its dollars are taken as they are. Set `units.deflator` when it is known.
- OG-Core reports amounts per adult. Cleaner air changes the number of adults, so the demand sent back to CLEWS is
  a total: amounts per adult times adults. The run report prints the change in adults.
- With the health connection, productivity changes over the years. OG-Core then pays pensions on the last year's
  productivity while people plan with their own years'. The pension bill is off by at most 0.0002% of GDP in the
  Philippine runs.
- In OG-Core people spend a fixed share of their budget on each good, unless the country sets a minimum amount
  (`c_min`). With none set, as in OG-PHL, a 7% dearer kWh means about 7% fewer kWh. Real homes usually cut back
  less, so connection 6 probably overstates the fall in homes' electricity use.
- Farming's use of water and land, and smoke inside homes, are not connected yet.
- Firms do not use less energy when it gets dearer: OG-Core's industries do not buy from each other. Only what people buy reacts.
- Complete runs were made for the Philippines only (CLEWs-PHL v36 with the eight-industry OG-PHL). For another country, start with
  `oglink preflight`. In the Philippine pair farming grows much less in CLEWS than in OG, so energy plans are on firmer ground than
  food and land plans.
