# Method, calibration data and lessons

Read this when you need to explain or defend a number, when an estimate looks odd,
or before refitting (`scripts/calibrate.py`).

## Contents
1. The model
2. Calibration data (model.json, fitted 2026-12-18)
3. Back-checks against campaigns that ran
4. Lessons from earlier costings
5. Refitting
6. Job shapes, lints and the queue model (plan.py)

## 1. The model

The physical core-hours of one LF job are μ × point_steps:

- **SW4**: point_steps = padded grid points × predicted time steps (`sizing.py`).
  - Padded points: the refined mesh with the 12 km supergrid sponge on every side
    and below. They run 1.09-1.13x under SW4's own count, because SW4 adds a
    curvilinear zone under topography.
  - Steps: (duration + pre-roll) / dt, with dt = K × CFL × finest spacing and
    pre-roll = 5.02 s / fc2 (4.5 s at 1 Hz, 9 s at 0.5 Hz).
- **EMOD3D**: point_steps = nx·ny·nz·nt, exactly as create-e3d-par computes them.

μ is fitted per (solver, machine, frequency, topography) on the **predicted** size,
so the spread includes the error in predicting the size. That error dominates:
- On the topography paper's 81 runs, μ against SW4's logged grid has log-sd 0.033.
- Against predicted sizes it is 0.07-0.21.

**Central** is the geometric mean of μ. **Cautious** is its 90th percentile,
taken on the costly side. This is the convention of darfield_rupture_gen_validation's
`sw4_calibration.py` and the realtime sizing.

μ covers the whole LF job: set-up, the station file and output. The batch total
adds two overheads, measured on the calibrating campaigns:
- `other_tasks`: velocity model, HF, BB, IMs, rupture, uploads.
- `retry_overhead`: failed LF jobs over succeeded ones.

## 2. Calibration data (model.json, fitted 2026-12-18)

μ is in physical core-hours per point-step.

| Solver | Machine | Band | Topo | n | μ central | μ cautious | log-sd | Jobs |
|---|---|---|---|---|---|---|---|---|
| SW4 | cascade | 1 Hz | yes | 98 | 4.21e-10 | 5.16e-10 | 0.18 | 2026-11-11..12-03 |
| SW4 | cascade | 1 Hz | no | 81 | 2.70e-10 | 2.92e-10 | 0.07 | 2026-11-16..17 |
| SW4 | mahuika | 1 Hz | yes | 86 | 5.55e-10 | 7.53e-10 | 0.21 | 2026-11-20..30 |
| SW4 | mahuika | 0.5 Hz | yes | 81 | 8.36e-10 | 9.42e-10 | 0.12 | 2026-09 |
| SW4 | mahuika | 0.5 Hz | no | 81 | 4.75e-10 | 5.65e-10 | 0.13 | 2026-09 |
| SW4 | rch | 1 Hz | yes | 15 | 5.54e-10 | 7.81e-10 | 0.26 | 2026-10..11 |
| SW4 | rch | 0.5 Hz | yes | 16 | 5.92e-10 | 1.17e-09 | 0.39 | 2026-10..11 |
| SW4 | rch | 0.25 Hz | yes | 7 | 1.13e-09 | 1.65e-09 | 0.48 | 2026-10..11 |
| EMOD3D | cascade | 100 m | – | 647 | 2.62e-11 | 2.84e-11 | 0.085 | 2026-12-08..17 |
| EMOD3D | marenostrum5 | 100 m | – | 293 | 3.08e-11 | 3.19e-11 | 0.05 | 2025 |

Where the rows come from:
- **Cascade SW4**: the topography paper's 1 Hz campaign (topography_runs/events
  run2, run3) and the subduction pilot.
- **Mahuika 1 Hz**: small_mag_crustal/run2.
- **Mahuika 0.5 Hz**: topography_runs' NeSI 0.5 Hz runs, from darfield's prior.
  They are charged as time stepping + input + the paged station file. They ran with
  the deep grid at 400 m, which is 800 m now, so this fit errs high.
- **RCH**: the realtime workflow's records, joined to the monitor's job run times
  where it has them (30 of 38), so whole jobs. Runs over 3x the median (a launcher
  without NUMA binding) are dropped.
- **Cascade EMOD3D**: the small-magnitude v8 runs and the large-magnitude validation.
- **MareNostrum 5 EMOD3D**: the CyberShake NSHM 2022 pilot (exact nx ny nz nt,
  vendored in `references/data/mn5_emod3d_cs_nshm_2022_pilot.csv`).

Overheads, as central / cautious (`model.json` `overheads`):
- **SW4 on Cascade**: other tasks 0.1% / 0.2%; retries 1.0% / 3.2%.
- **SW4 on Mahuika**: other tasks 0.2%; retries 11% (one campaign; jobs killed at
  their time limit before the table's TIME_FACTOR went to 2).
- **EMOD3D on Cascade**: other tasks 2.3% / 4.2%; retries 13% / 35% (counting only
  failed and submit-failed jobs, not ones still running).
  - The large-magnitude campaigns' failures were not timeouts. Cook Strait's and
    ChCh 6.2's first x_large/large attempts failed after about 21-25 h, against a
    36 h limit and about 6-7 h for a successful run: hangs or crashes.
  - Cook Strait spent 1.45x its successful core-hours on them.
  - So one hung job can cost several runs. A walltime set near 1.5-2x the
    cautious wall time caps the loss.

**SW4 against EMOD3D.** Per point-step, SW4 costs 16x EMOD3D with topography and
10x without. The topography paper's cost_model.py assumed 3x, which is wrong.

SW4's refined grid holds far fewer points, though. One 26.7.1Hz Mw 5 domain
(221 × 250 × 31 km) is 4.2e12 point-steps in SW4 and 4.8e13 in EMOD3D at 100 m.
On Cascade that comes to about 1,800 and 1,250 core-hours, so SW4 costs about
1.4x EMOD3D for the same realisation.

## 3. Back-checks against campaigns that ran

- **Subduction pilot (Cascade, 17 events)**: predicted about 86,000 physical
  core-hours (README). The monitor shows 167,641, which halved for SMT is 83,800.
- **Darfield (NeSI, 29 realisations)**: a first estimate of 1,165 core-hours each,
  a later central of 839, and an actual mean of about 824.
- **Historical directivity (REANNZ)**: the 0.5 Hz runs came in at 0.72-0.97 of
  central.
- **Realtime on RCH, 1 Hz**: actual over estimate was 0.16-0.98, median 0.59. This
  model over-predicts on RCH. Keep it: the cautious side is the safe one for
  budgeting.
- **Maule (Chile)**: the cautious figure was 5% over the Valparaíso pilot.

## 4. Lessons from earlier costings (survey of ~/src, 2026-12-18)

- **SMT double counting.** Cascade's PBS `ncpus`, Slurm's AllocCPUS and `sacct`
  CPU time all count both threads of a core. The monitor's `core_hours` for Cascade
  are 2x physical. Mahuika jobs use `--hint=nomultithread`, so their monitor cores
  are physical.
- **Count the sponge.** The bare domain undercounts by 1.74x on small domains and
  1.3x on large ones. `workflow.sw4.gridpoints_from_domain` omits the sponge.
- **Topography.**
  - It costs about 1.44x per point-step and 1.76x per run, because dt shrinks too.
  - Steep terrain (Fiordland, the Southern Alps) shrinks dt by up to 1.65x. One
    realtime cycle took 1.4x its steps and timed out.
  - So domains in high terrain sit in the cautious tail. For the most expensive
    realisations, predict dt from the DEM with realtime_simulation_workflow's
    terrain_dt.py.
- **Refinements change under the same version name.** The 0.5 Hz deep grid went
  400 → 800 m, and the 200 m layer's bottom went 5 → 3 km. Size from the
  realisation's own `refinements` section, not the defaults.
- **Station file.** SW4 built its HDF5 station file at 48 ms a station before
  ucgmsim/sw4#15 (21% of a run with 50k stations), and at 0.55 ms paged. An old
  SW4 build costs more.
- **Pre-roll.** It is 4.5 s at 1 Hz, 9 s at 0.5 Hz and 18 s at 0.25 Hz. It matters
  for short durations.
- **Attenuation.** 0.5 and 0.25 Hz use 2 mechanisms, which saves 13.5% against 3
  at 1 Hz. `failonnan` adds 10%.
- **Node count.** Cost per point-step barely changes with node count over the shapes
  calibrated (EMOD3D 8-55 nodes on MN5; SW4 1-16 nodes). A shape far outside that,
  such as SW4 thinly spread across many nodes, loses efficiency. RCH lost 40% to
  communication on 96 cores across 8 nodes.
- **Time limits make retries.** A job whose cautious wall time is near its limit
  costs a whole failed run. Check `--cores` and `--time-limit-hours`.
- **Non-LF stages are small** for SW4 (≤ 2%). They are larger for EMOD3D campaigns
  (2-7%), where HF, velocity models and IMs scale with realisations.
- **One domain per event, not per realisation, can halve a campaign.** Realisations
  of one event that share a domain and velocity model still each run their own LF
  job, as joint_ruptures does. The velocity model is generated once, so count
  `generate_velocity_model` once.
- **Log-space means are medians.** exp(mean log) underestimates the mean by
  exp(σ²/2). That is 2% at σ = 0.2. The batch's expected total is about that much
  over central.

## 5. Refitting

`scripts/calibrate.py --token-file <the user's read token>` rebuilds `model.json` and
`calibration_runs.csv` from the monitor and these campaigns' realisations (under
`~/src`). It keeps `transfers`.

To add a campaign, append a `Source` in `calibrate.py`. It needs:
- the monitor workflow id;
- the LF task names;
- the solver, machine and band;
- a function from a job (cycle, name) to its realisation JSON (by cycle line in
  events.txt, or by event suffix).

The realisation must hold the domain the job ran. Then refit, update this file's
table and dates, and update `clusters.md`.

## 6. Job shapes, lints and the queue model (plan.py)

**Memory.** SW4 needs about 440 B a predicted grid point: SW4 reports 390 B a point
on RCH in single precision, and its own count runs 1.12x the predicted one. A request
adds 1.5x, because a few ranks peak far above the rest (validation_subduction). EMOD3D
needs create-e3d-par's 4 x 31 B a point, and a request adds 1.2x. The monitor's
`max_rss_gb` can't be used for either: on Mahuika it is the batch step only (about
0.1 GB), and on Cascade it covers one node.

plan.py leaves out the rupture. SW4's `readRuptureHDF5` broadcasts the whole file to
every rank, which then copies it into source objects, so a node also needs about
2 x ranks a node x the size of `srf.h5`, however many nodes the job has. This is small
for moderate events and dominates for large ones: on Cascade (48 ranks a node, Dec 2026)
three events of Mw 7.6-8.0, with 377,000-927,000 subfaults and a 0.6-2.0 GB `srf.h5`,
were killed at 140-180 GB a node. Against four running jobs with 233,000-293,000
subfaults, grid plus 2 copies came within about 5% of the memory used. It is untested
above that size. `srf.h5` took 1.1-3.3 KB a subfault, so estimate it from the rupture
area when it does not exist yet. Add this term by hand for large events.

**Shapes.** Nodes for memory first, then enough to finish within the target wall
time at the cautious cost, up to the per-job limit. The walltime is max(1.25 x
cautious wall, cautious + 0.5 h), rounded up to 0.5 h.

Both ways of getting the limit wrong cost core-hours:
- Too short: the job times out and the whole run is wasted.
- Too long: a hung job burns the whole limit. The large-magnitude EMOD3D
  hangs ran about 21 h of a 36 h limit, against 7 h runs.

**Queue model.** A Monte Carlo of the campaign:
- Every LF job is submitted at the start, or as the flow's queue limit allows.
- Each one waits a time drawn from the machine's measured waits.
- It runs once the campaign's running nodes fit under a cap. The cap is the flow's
  queue limit, else a peak drawn from past campaigns of 20+ LF jobs on the machine,
  and never more than the user cap (Mahuika's 2688 cores).
- Run times are lognormal around the central wall time with the fit's spread.
- Failures re-run with the retry overhead's probability.

The waits leave out two kinds of record:
- Waits behind the campaign's own jobs, when it was at its peak jobs or nodes. The
  cap models those.
- Waits longer than the campaign itself: bad records, such as requeued jobs.

**Back-check**, fed each campaign's actual run times and node counts (refit 2026-12-18,
with waits by request size and failed submissions excluded):

| Campaign | LF jobs | Actual | Simulated P10 / P50 / P90 |
|---|---|---|---|
| small-magnitude EMOD3D v8, Cascade | 552 | 4.8 d | 2.2 / 3.6 / 5.3 |
| topography run2, Cascade | 81 | 4.8 d | 2.0 / 3.4 / 5.1 |
| subduction pilot, Cascade | 17 | 0.7 d | 0.6 / 1.3 / 1.9 |
| topography run3, Cascade | 81 | 1.4 d | 1.5 / 2.3 / 2.7 |
| Cook Strait, Cascade | 7 | 1.8 d | 0.5 / 0.8 / 1.6 (its hung attempts re-ran) |
| small_mag_crustal, Mahuika | 86 | 10.9 d | 5.0 / 5.2 / 6.2 (17 timeouts, and cylc's run-ahead staged the jobs) |

Three of six land between P10 and P90, two are just outside, and the misses lean
optimistic by up to 2x. So quote P50 to P90, and plan on the P90: "about D days, up
to E". When the user knows their flow's queue limit or a site cap, pass
`--max-concurrent-jobs` or `--max-concurrent-nodes`: the cap is the largest single
source of spread. A job bigger than the cap runs alone. On RCH that makes 8-node jobs
serial, which is why its range is narrow. Queues drift with load, so refit after campaigns.
