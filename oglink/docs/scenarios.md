# Scenarios: run them, find them, compare them, share them

A scenario is one change, solved in both models until they agree. The change can be a plan for energy, land and water, an economic reform, or both.

| To | On MUIOGO's *Linked* page | In a terminal, or through an assistant |
|---|---|---|
| Run one | *Run a scenario* | `simulate --case <linked case> --clews <plan> --og <reform folder> --name "Coal phase-out"` |
| See all of them | *All scenarios* | `scenarios` |
| Compare up to four | tick them in the list | tick them in the page that `scenarios` writes |
| Open one | click its name | `results "Coal phase-out"` |
| Run one again | *Start from* | `simulate --from "Coal phase-out"` |
| Change one part of it | *Start from*, then choose the part | `simulate --from "Coal phase-out" --og <reform folder> --name "Coal and tax reform"` |
| Take one part out | *No change* in that part | `simulate --from "Coal and tax reform" --og none --name "Coal only"` |

Start each command with `muiogo-ai link` (it fills in the folders) or with `python -m oglink`.

## Read a first result

`results.html` opens by itself on MUIOGO's page. Every figure compares the country with the scenario and without it, in the same year.

1. **The line under the title** says if the two models agree. If they do not, the numbers are not a result yet: run more rounds (`--rounds`).
2. **The main results.** GDP, the price homes pay for electricity, emissions, and what electricity is made from. How much electricity homes use, the
   extra cost of the plan, the interest rate and deaths from air pollution come next, each with the connection it belongs to.
   *GDP* is at constant prices: more or less is produced, whatever happens to prices. *The price homes pay* has the purchase tax in it, and what the
   public budget pays is taken off. So when the budget pays instead of customers, the price shows it, and moving the money alone does not change GDP.
3. **The nine connections.** For each: what one model sent, and what the other did with it. A connection that had nothing to do says why.
4. **What each connection adds**, when the scenario was run with `--each-channel`. Each is measured on top of the ones above
   it, so together they are the whole.

Three questions to ask of any result:

- *Is it the plan, or a gap between the two models?* See [which gaps matter](linked-baseline.md#which-gaps-matter-for-which-plan).
- *Who pays?* Customers do, in prices, unless the scenario says that the public budget pays a part. The page then shows both parts.
- *Which cost is it?* The preview gives the cost before the economy answers. *Extra cost of the plan* on the page is what the same services cost more. People
  then use a little less, so the country's total spending rises by less than that.
- *Is it a year of the debt rule?* From a set year on (2036 for the Philippines, shaded in the figures) the economy model changes public services every
  year to bring public debt back to its target. It does so with the scenario and without it, so a figure shows only the extra change. The
  page says how big that is, in % of GDP. When it is small beside the change in GDP (less than a tenth), the later years stand. When it is large, they mostly
  show how the debt gets paid. The last year before the rule is then the safer one, and the figures give it too. But look first if the plan has done its work
  by then: a plan that ends coal in 2040 has cost little by 2035, and GDP can still be up in that year and down later.

The final plan is also a run of the linked case in MUIOGO, under the scenario's name, so all of MUIOGO's own tables and figures work on it.

## Where a scenario is kept

| What | Where | Size |
|---|---|---|
| A card: everything that was put in, and the main answers | in the linked case: `oglink/scenarios/<name>.json` | 20 KB |
| The final plan, as a run | in the linked case: `res/<name>/` | 130 MB for the Philippines, with what MUIOGO keeps to show it |
| Everything else: pages, figures, tables, both models' output of each round | the results folder: `scenarios/<name>/` | 250 to 700 MB |

The results folder is `~/.muiogo/oglink-runs`, or `link-runs` in the workspace of MUIOGO-AI. Every number of a scenario is in its `results.csv`, and of
all scenarios the main ones in `scenarios.csv`: one row for each result, one column for each year, the layout other scenario databases use. Figures are `.svg` files in
`figures/`.

A case whose name ends in `_linked_loop` is the link's own working copy. It is made again in every run: do not work in it, and ignore it in lists.

## Share

- **The answer:** send `results.html`. It is one file and needs no network.
- **The numbers:** send `results.csv` or `scenarios.csv`.
- **Everything, so someone else can run it:** export the linked case from MUIOGO and send the zip. The cards are inside, so the other person sees the
  same scenarios in the list and can repeat them by name. They need the same economy model, with its baseline solved.

When a scenario is repeated, the link first compares: the case, the plan, the reform, the baseline and the versions. It says what is different, and at the
end if the answer is the same. If the linked case no longer has the values of the plan, it stops and names them.
