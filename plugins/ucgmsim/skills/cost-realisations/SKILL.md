---
name: cost-realisations
description: Estimate the core-hours (central and cautious) of running a batch of ground-motion simulation realisations (realisation.json files) with SW4 or EMOD3D on a given HPC cluster (Cascade, Mahuika/REANNZ, RCH, MareNostrum 5, or a new one), conditioned on the Cylc workflow (flow.cylc) that will run them. The model is fitted to measured jobs in the cylc monitor (cylc.lispandfound.xyz). Use it whenever someone asks how much compute, how many core-hours, RSUs or node-hours, or how big an allocation a set of realisations, events, ruptures or a simulation campaign will need. Also use it for "can we afford N simulations", "how long will this campaign take", choosing job shapes and walltimes, linting a flow.cylc's resource requests, comparing machines or SW4 against EMOD3D, and checking that a campaign fits a budget or its jobs fit their time limits, even if "core-hours" isn't said.
---

# Costing a batch of realisations

The answer is two numbers in **physical core-hours**:
- **central**: the geometric mean of the fitted cost.
- **cautious**: every factor at its 90th percentile on the costly side.

This is the convention of the topography paper and the earlier campaign costings.
Lead with both and with the assumptions behind them, because the assumptions
(solver, machine, workflow shape) move the answer more than the fit does.

The scripts are in `scripts/`. Run them with `python3`: they use only the standard
library, plus ucgmsim/workflow's `generate-domain` for sizing. The per-machine fits
are in `references/model.json`.

## 1. Pin down the inputs

- **Realisations**: files or directories of realisation JSON.
- **Solver**: SW4 unless the user asks for EMOD3D. Say "SW4 (the default)" in the
  answer, so the choice is visible and easy to change. If their flow.cylc runs
  EMOD3D, or both solvers, point out the mismatch, and cost what the flow runs if they agree.
- **Machine**: cascade, mahuika, rch or marenostrum5. Take it from what the user
  says, else from flow.cylc's platforms (step 2). If neither settles it, ask:
  Mahuika costs about 1.3x Cascade per point-step for SW4. For a machine the model
  doesn't know, see step 6.
- **flow.cylc**: if the user has one, or the realisations sit in a workflow
  directory, use it to condition the numbers (step 2).
- **What has already run.** If the batch belongs to a campaign that has started
  (an existing workflow run, an IM database or output directory with some events, or
  the monitor's `tasks WORKFLOW` with a token), cost the remainder as well as the
  whole. Say which events you counted as done, and how you know.

## 2. Read the workflow's shape

    scripts/flow_shape.py FLOW_DIR [--set 'VAR="value"' ...]

It resolves the flow with `cylc config`, then lists:
- the platforms, so the machine;
- the LF tasks with their cores, nodes and time limits;
- whether a task such as `size_sw4` broadcasts the shape at run time;
- task parameters;
- whether LF tasks are alternatives (`estimate:small? => emod3d_small | ...`, one
  of which runs).

If `cylc config` needs template variables, the error names them. A justfile's
install recipe usually shows the `--set` flags. Read flow.cylc yourself as well:
the script finds the facts, and you judge what they mean for cost. Work out:

- **LF runs per realisation.**
  - Parallel variants each run: `sw4<topography>` with topo and notopo gives
    `--variants topo,notopo`.
  - Two velocity models, or SW4 and EMOD3D both, give `--lf-runs-per-realisation`
    2, or cost each solver separately and add them.
- **What one realisation is.** Is a realisation file one LF job (cycle N = line N
  of events.txt), or does it fan out (R1..R11 each running EMOD3D)? Is the batch the
  user gave the same set as the flow's events list?
- **Job shape.**
  - Pass the LF task's cores (physical: halve Cascade's PBS `ncpus`) and its
    execution time limit to estimate.py as `--cores` and `--time-limit-hours`.
  - Jobs whose cautious wall time is near the limit will time out, and each
    timeout is a whole wasted run. A limit far above it is a cost too: a hung
    job burns the whole limit. Large-magnitude EMOD3D attempts hung for about
    21 h of a 36 h limit, against 7 h runs. Suggest a limit of about 1.5-2x the
    cautious wall time.
  - If the shape is broadcast per event from a table (`sw4_<site>.txt`,
    events.txt columns), read the table instead.
- **Band and topography**: from the realisations' `defaults_version` (26.7.1Hz,
  26.7.0.5Hz, ...) and their `topography` command, unless the flow changes them.

Without a flow.cylc, say you assumed one LF job per realisation at its own
topography setting, and suggest they share the flow for a firmer number.

## 3. Size the realisations

    scripts/size_realisations.py REALISATIONS... --out sizes.csv [--solver emod3d] --jobs 12

A realisation without a `domain` gets one from `generate-domain --solver <solver>`
on a scratch copy; the originals are never touched. It takes about 3 s per realisation,
and runs in parallel. It needs ucgmsim/workflow: a checkout's `.venv` (default
`~/src/workflow`), else `uv run --with ucgmsim-workflow`. The domain depends on the
solver, so size for the solver being costed. Rows that fail are listed: say how many,
and why.

## 4. Estimate

    scripts/estimate.py sizes.csv --machine cascade [--solver emod3d] \
        [--variants topo,notopo] [--lf-runs-per-realisation 2] \
        [--cores 1536 --time-limit-hours 12] --out per_realisation.csv

It prints:
- LF central and cautious;
- the other-task and retry overheads for that solver and machine;
- the total;
- the fit used, with its n and calibration dates;
- how many runs fall outside the calibrated sizes;
- the largest realisations;
- the jobs whose cautious wall time crowds their limit;
- LF core-hours by tectonic type (when the batch mixes them) and by magnitude bin;
- domains that have run before on that machine (same event and point-steps in
  `calibration_runs.csv`), with measured cost against central. Where a measurement
  exists, budget from it.

`--json` gives the same for further work.

If a fit is missing (say 0.5 Hz on Cascade), it borrows one from a related fit and
says how. Report that as borrowed.

## 4b. Plan the jobs: shapes, walltimes, lints, duration

Always run this after estimating. Someone costing a campaign also needs to know
what to request, whether their flow requests it well, and how long the campaign
will take on the cluster.

    scripts/plan.py per_realisation.csv --machine cascade [--solver emod3d] \
        [--nodes 8 --mem-gb-per-node 150 --time-limit-hours 12] \
        [--max-concurrent-jobs N] [--target-hours 12] --out plan.csv

- **Current request.** Pass the LF task's nodes (or physical `--cores`), its
  memory and its time limit from step 2. Then the script lints them and projects
  the campaign with both that shape and the suggested ones. Pass the flow's cylc
  queue limit on LF tasks as `--max-concurrent-jobs`, if there is one.
- **Suggested shapes.** Nodes for memory first, then enough nodes to finish within
  `--target-hours` at the cautious cost. Shapes are grouped into size classes, each
  with a walltime of about 1.25x its cautious wall time. That is enough to avoid
  timeout reruns, and no more, because a hung job burns its whole limit and short
  limits backfill sooner. Use 6-8 h for queue-friendly jobs on a busy machine, or
  more when node count is the constraint.
- **Lints.**
  - Timeouts certain or likely.
  - Limits far longer than needed, with the core-hours at stake.
  - Jobs given at least twice the cores they need.
  - Out of memory, or tight memory.
  - Memory over-requested, where it is charged.
  - One shape for a batch whose sizes span more than 4x.
  - Jobs that can't fit the machine.
- **Large events: double-check memory and wall clock time.** plan.py sizes
  SW4's memory from grid points only, but every rank also holds the whole
  rupture file twice. For events of about Mw 7.5 and up, add
  2 x ranks a node x the size of `srf.h5` to each node's memory
  (`references/method.md` §6), and check each one's walltime against its own
  cautious wall time. Say in the report which events you raised.
- **Duration.** P10, P50 and P90 days from first submission to last finish, from a
  Monte Carlo of the queue. It uses waits measured on that machine and a cap on
  concurrent nodes, drawn from past campaigns or set by the flow's queue limit.
  Against past campaigns it leans optimistic by up to 2x (`references/method.md`).
  So quote P50 to P90, plan on the P90, and flag the script's warnings when a
  machine has little queue data or an assumed cap.
- **A flow that broadcasts a shape per event** (from a table such as
  events.txt columns): don't lint its single default request. Plan from the
  table's shapes, or from the suggested ones.

## 5. Check the model is current

`model.json` has `fitted` and per-fit `first_job`/`last_job` dates, and
`references/clusters.md` has a **review by** date for each machine. If the fit is
more than about three months old, a review date has passed (Mahuika migrates in
January 2027), or the user mentions newer campaigns, offer to refit:

    scripts/calibrate.py --token-file PATH

The monitor needs a read token. Ask the user which token file to use (theirs is
conventionally `~/.config/cylc-monitor/reader-token`). Don't go looking for one;
the scripts refuse without it. Pass it as `--token-file`, and never print the token.
To add a new campaign as calibration, see `references/method.md` §5. The token also
lets you check a fresh campaign's actual cost against an estimate:
`scripts/monitor.py --token-file PATH tasks WORKFLOW` (physical core-hours by task family).

## 6. A machine the model doesn't know

Follow `references/new-cluster.md`:
1. Dispatch research agents in parallel: one for hardware and charging, one for
   transfer evidence. Use the briefs as written there.
2. Transfer a fit by STREAM bandwidth per core from the most similar calibrated
   machine, with a wider spread.
3. Record it with `scripts/record_transfer.py` and add the machine, with dates, to
   `references/clusters.md`.
4. Report the result as a transfer, not a calibration.

## 7. Report

Use this shape. Keep it short; the per-realisation and plan CSVs hold the detail.

    ## Core-hour estimate: <N> realisations, <solver> on <machine>

    **Central ~X, cautious ~Y core-hours; about D days on <machine>** (P50, P90 E days)

    Assumptions: SW4 (the default) | <band>, <with/without> topography | <machine> |
    <workflow shape: LF jobs per realisation, cores, time limit, from flow.cylc or assumed>

    | | central | cautious |
    |---|---|---|
    | LF (<n> jobs) | | |
    | other tasks (HF, BB, IM, VM) | | |
    | failed-job reruns | | |
    | **total** | | |

    Per realisation: median <a>, largest <b> (<name>).

    | by tectonic type / magnitude | n | central | cautious | median | largest |
    |---|---|---|---|---|---|
    <estimate.py's breakdowns: tectonic type when the batch mixes them, then
     magnitude bins; skip for a handful of realisations>
    Basis: <fit>, n=<n>, jobs <dates>; <any borrowed or transferred fit, extrapolation>.

    ### Job shapes
    <the size-class table: nodes, jobs, walltime, memory per node>

    ### Problems with the current request
    <the lints that apply, each with what to change; omit if none or no flow>

Then add only the caveats that matter here:
- On Mahuika, RSUs ≈ 1.4 × core-hours + 0.2 × GB-hours of memory requested.
- Realisations in steep terrain sit in the cautious tail.
- Mahuika changes in January 2027.

Core-hours here are physical core-hours, and that is what to report. Convert
internally where a scheduler counts otherwise: halve Cascade's PBS `ncpus` before
passing cores to the scripts, and describe job shapes in physical cores and nodes.
Leave SMT out of the answer entirely, including caveats about what the scheduler
or monitor will show, even when the flow's request is written in `ncpus`. The user
knows how their sites count, and the aside is noise. Mention it only if they ask.

Round to two significant figures. The cautious figure is deliberately pessimistic,
since it takes every factor at P90 together. If someone wants a budget with a set
probability of covering the batch, explain that the per-realisation errors partly
average out over a large batch, but a machine-wide speed error doesn't.

For the reasoning behind any number, the calibration data, back-checks against
real campaigns and pitfalls (SMT, sponge points, refinements changing under one
version name, station files, terrain dt), read `references/method.md`.
