Linked: a plan in both models
=============================

The **Linked** page runs one scenario in CLEWS and OG-Core, in turn, until
the two agree. The scenario can be a plan for energy, land and water, an
economic reform, or both. The page shows what each model does to the other.

Before you start
----------------

You need, for the same country:

- a CLEWS case with a solved run without a new policy;
- an installed OG-Core country model that has several industries, with a
  solved baseline. In :doc:`/og-core/cases`, choose the several industries
  under **Industries** when you create the baseline. A country's own solved
  example also works.

Click **Linked** in the top bar. If the page says that a part is missing, it
also says how to get it.

1. Check and connect the two models
-----------------------------------

Do this once for a country.

1. Open **Connect**. Choose the case, its run without a new policy, the
   country and its solved baseline.
2. Click **Check**. It takes less than a minute and changes nothing. The
   panel on the right says if the two models can run together, and what to
   repair first.
3. Untick the plans you do not need, then click **Connect**. MUIOGO makes a
   copy of the case, in which both models use one price of equipment and one
   past, and solves its runs again. The first case does not change.

**Check:** the connected models appear under **Run a scenario**.

2. Run a scenario
-----------------

1. Open **Run a scenario** and choose the connected models.
2. Choose a plan, an economic reform, or both. Plans are runs of the linked
   case, so make a new one there. Reforms are solved reforms of the same
   baseline.
3. Open **Who pays** if the public budget pays a part of the extra cost.
   Otherwise customers pay it in their prices.
4. Click **Preview** to read what will change in each model. It solves
   nothing.
5. Click **Run**. The panel shows each round. You can leave the page; the run
   goes on. **Stop** ends it.

One run at a time: a scenario waits until an OG-Core run is finished, because
both use the whole computer.

**Check:** the results page says that the two models agree.

Some figures have shaded years. In these years OG-Core changes public services
to bring public debt back to its long-run target, with and without the
scenario. The first years show what the scenario does; the shaded years show
that repair as well. The line under the figures gives its size.

If you stop a run while CLEWS solves, that one solve still finishes. A new run
can start a few minutes later.

3. Find, compare and share scenarios
------------------------------------

.. list-table::
   :header-rows: 1
   :widths: 32 68

   * - To
     - Do this
   * - See every scenario
     - Click **All scenarios**.
   * - Compare
     - Tick up to four of them. Click a name to open its results.
   * - Run one again, or change one part
     - Choose it under **Start from**, then choose the part to change.
   * - Work with the final plan in CLEWS
     - Open the linked case. The plan is a run with the scenario's name.
   * - Share
     - Export the linked case. It holds its scenarios, so another person with
       the same country model can repeat them by name.

The link's own guides are in ``oglink/docs``. ``the-nine-connections.md`` shows
in pictures what passes between the two models. ``linked-baseline.md`` says
which differences between them matter for which plan.
