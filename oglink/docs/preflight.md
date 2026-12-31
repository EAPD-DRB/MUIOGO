# Can these two models run together?

`preflight` looks at a CLEWS case and an OG model before anything is solved. It takes about ten seconds.

```bash
python -m oglink preflight --country phl --case Philippines_v36 --base BASE_RUN --policy COAL_RUN --og-baseline <OUTPUT_BASELINE folder>
```

`--policy` and `--og-baseline` can be left out. Without a policy run the lines show what stands behind each connection today. Without a solved
OG baseline the two models cannot be compared, and the page says so. For runs outside MUIOGO's storage, name the csv folders with
`--clews-base` and `--clews-reform`.

It writes `preflight.html`, a page to look at, and `preflight.json`, the same for MUIOGO or an assistant. The command ends with an error code
when a run is not possible.

## The page

| Part | Question | How to read it |
|---|---|---|
| Lamp and headline | Can they run together? | green: yes. Amber: yes, and some lines do not fully work. Red: not yet |
| Five steps | What do I do next? | the filled one is next. *Improve data* is optional: a run works without it |
| Eight lines | What passes between them? | the lamp says if it works, the thickness how much money it carries. A line that is off says why |
| Bars and dots | Do they describe the same country? | bars: the power sector today. Dots: how much bigger each sector gets. A long amber bar between two dots is a gap |

Click anything to see what it means and how to fix it.

## The five steps

1. **Fix errors.** Something stops a run, for example a name that is not in the case, or an economy model with one industry. The link needs
   several industries: with one, a power plan cannot reach the electricity industry or the homes that use it. Every command refuses it.
2. **Solve economy.** The OG baseline has to be solved before the two can be compared or run.
3. **Improve data.** Numbers that look wrong, by where they are: the settings, CLEWS, the OG model, or a gap between the two. The link does not
   hide or repair them.
4. **Connect.** One price of equipment and one past in both models ([linked-baseline.md](linked-baseline.md)).
5. **Run.**

## What it can and cannot know

With a solved OG baseline it goes through the run itself, with an economy that does not react. So the page and a run cannot disagree on what
works. Without one it reads the OG model's own files.

It cannot see that a price in CLEWS was made up, or that a whole sector is missing. It compares the two models with each other and with a few
wide limits, such as the total cost of CLEWS as a part of GDP (1% to 40%).

`check` stays as it was: the same tests of the CLEWS runs, as text.
