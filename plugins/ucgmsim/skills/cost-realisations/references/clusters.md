# Cluster registry

Each machine the cost model knows: hardware, how its scheduler counts cores, what
it charges, and how well each solver is calibrated on it. Every fact has a date:
the date it was checked, or the dates of the jobs that calibrated it. Treat a
fact older than about six months, or past its **review by** date, as stale.
Re-check it (a research agent, as in `new-cluster.md`) before you lean on it,
and update this file with the new date.

Core-hours in this skill are **physical** core-hours. Calibration fits live in
`model.json` (`groups`, with `first_job`/`last_job`); this file is the human-readable
side of it.

## Summary

| Machine | SW4 | EMOD3D | Counts cores as | Last checked | Review by |
|---|---|---|---|---|---|
| cascade | fitted, 1 Hz (n=98 with topography, n=81 flat), jobs 2026-11-11..2026-12-03 | fitted, 100 m (n=647), jobs 2026-12-08..2026-12-17 | PBS `ncpus` = SMT threads, 2x physical | 2026-12-18 | 2027-06 |
| mahuika | fitted: 1 Hz with topography (n=86, 2026-11-20..30); 0.5 Hz with and without (n=81 each, 2026-09) | none: transfer | Slurm, `--hint=nomultithread`: physical | 2026-12-18 | **2027-01-14: platform migration 7-14 Jan 2027** |
| rch | fitted from the realtime workflow: 1 Hz (n=15), 0.5 Hz (n=16), 0.25 Hz (n=7), mostly whole jobs, small domains | none: transfer | Slurm, physical, shared nodes | 2026-12-18 | 2027-03 |
| milan (Mahuika milan partition) | transferred: mahuika genoa x 1.55, log-sd 0.4 (2026-12-18) | none: transfer | Slurm, `--hint=nomultithread`: physical | 2026-12-18 | **2027-01-14: platform migration** |
| marenostrum5 | none: transfer (one 2 Hz calibration event, not in the model) | fitted, 100 m (n=293, 2025) | Slurm, physical | 2026-12-18 | 2027-06 |

## cascade (Earth Sciences New Zealand, HPE)

- **Hardware**: 2x AMD EPYC 9654 (Genoa, 96 cores each), 192 physical cores and 384
  threads a node, 12 DDR5-4800 channels a socket (about 922 GB/s peak, about 770 GB/s
  STREAM a node, ~4.0 GB/s a core), 755 GiB a node, InfiniBand; 320 nodes. Sources:
  NIWA, 2025-05-30; HPE press release, 2025-09; the topography paper (arXiv
  2610.33399, 2026-10-24). STREAM: AMD's EPYC 9004 tuning guide (undated). Checked 2026-12-18.
- **Scheduler**: PBS Pro. `-l select=N:ncpus=384:mpiprocs=192:ompthreads=2`; `ncpus`
  counts SMT threads, so the cylc monitor's `cores`, `core_hours` and `rsu` for
  Cascade jobs are **twice** the physical figures. Whole nodes. Observed in job
  scripts, 2026-11/12; no public user docs.
- **Charging**: not public. Report physical core-hours; the SMT doubling is an
  internal conversion, not something to put in the answer.
- **Calibration**: SW4 1 Hz on 8 nodes x 384 ranks x 4 threads (topography paper),
  and 2-16 nodes (subduction pilot). EMOD3D 100 m on 1-7 nodes (small and large-magnitude
  validation). Shapes vary across these without changing the cost per point-step
  much: node count mostly trades against wall time.

## mahuika (REANNZ, formerly NeSI)

- **Hardware**: genoa partition, 2x AMD EPYC 9634 (84 cores each), 168 physical
  cores a node (166 usable: 2 are kept for the WEKA client), 12 DDR5-4800 channels
  a socket (about 922 GB/s peak, ~4.4 GB/s STREAM a core by inference), 384 GB a node,
  44 nodes. The milan partition is 2x EPYC 7713, 128 cores (126 usable), 8 DDR4-3200
  channels a socket (~2.7 GB/s STREAM a core), 512 GB or 1 TB. Source:
  docs.nesi.org.nz Hardware (2026-11-11), NUMA (2026-11-19), SMT (2026-07-08).
  Checked 2026-12-18.
- **Scheduler**: Slurm. SMT is on, but `--threads-per-core=1` is the default and the
  workflows add `--hint=nomultithread`, so a requested CPU is a physical core
  (`sacct`'s AllocCPUS and CPU time show 2x). QoS limits: 5376 SMT CPUs (2688 cores)
  per user at once, and at most 10 nodes per job in practice.
- **Charging**: RSUs. genoa costs 1.4 RSU a core-hour + 0.20 RSU a GB-hour of memory
  requested. milan costs 0.9 + 0.1286. Source: "What is an allocation" (2026-10-13).
  If the user's allocation is in RSUs, give core-hours x 1.4 plus memory: SW4 at
  1 Hz asks for about 1.9 GB a core, so about 1.8 RSU a core-hour.
- **Calibration**: SW4 1 Hz on genoa, 164-492 cores (1-3 nodes), 2026-11. SW4
  0.5 Hz with and without topography, 2026-09 (an older refinement set, so the fit
  errs high). Milan is not calibrated: transfer from genoa by STREAM per core (x1.55, recorded 2026-12-18, see "milan" below;
  `new-cluster.md`).
- **Warning**: REANNZ migrates the platform on 7-14 January 2027 (site banner, seen
  2026-12-18). After that, re-check this entry's hardware and partitions. Treat the
  Mahuika fits as **transferred** until a new campaign has recalibrated them.

## rch (University of Canterbury Research Compute Hub)

The realtime simulation workflow runs here, among others.

- **Hardware**: not public beyond "9 physical nodes" (UC eResearch page, 2026-09-28).
  The realtime flow sizes to 96 cores and 580 GB a node (its CORES_PER_NODE and
  MEM_PER_NODE_GB, 2026-11). Partition `medium` (also `short`).
- **Scheduler**: Slurm, shared nodes, physical cores with `--hint=nomultithread`. SW4
  jobs ask for cores "wherever free" over up to 8 nodes. NUMA binding matters a lot: a
  launcher without `numa_bind.sh` ran SW4 5-20x slower, and calibrate.py drops those
  runs as outliers.
- **Charging**: none known.
- **Calibration**: the realtime workflow's run records (1 Hz n=15, 0.5 Hz n=16,
  0.25 Hz n=7, 2026-10-02..11-29). 30 of the 38 are joined to the monitor's job run
  times, so they cover the whole job. The other 8 are time stepping only. Its domains
  are small (realtime events), so a batch of large ruptures is mostly extrapolated:
  estimate.py says how many. The spread is wide: log-sd 0.26-0.48.
- **Overheads**: from realtime/run1 since 2026-11-05, after bring-up. Retries are 33%,
  almost all one 1 Hz job that hit its 24 h limit on 192 cores (2026-11-25). That is
  real, but it is one event: right-sized limits (plan.py) are the fix.
- **Queue**: 1-node (96-core) jobs start at once (median 0.01 h, P90 2.4 h), but
  2-node (192-core, 1.16 TB) jobs wait (median 1.6 h, P90 16 h). The realtime flow
  saw 10 h waits with nothing ahead, because the short partition rarely has 48 free
  4-core ranks. So on RCH, small jobs finish sooner. No campaign has run enough
  jobs at once to show a concurrency cap: plan.py assumes 4 of the 9 nodes, so pass
  `--max-concurrent-nodes` if you know better.
- **Fit for big campaigns**: a 300-rupture 1 Hz batch is about 3.2M core-hours. That
  is about 170 days at 4 nodes, so RCH suits realtime events and small batches, not
  campaigns.

## marenostrum5 (BSC, GPP partition)

- **Hardware**: 2x Intel Xeon Platinum 8480+ (56 cores, 2.0 GHz), 112 cores a node,
  8 DDR5-4800 channels a socket (614 GB/s peak, about 410 GB/s STREAM a node, ~3.7 GB/s a core),
  256 GB (6192 nodes) or 1 TB (216), InfiniBand NDR200. Sources: arXiv 2503.09917
  (2025-03-13); TOP500 (November 2026). Checked 2026-12-18.
- **Scheduler**: Slurm, physical cores. gp_resa allows up to 200 nodes and 72 h.
- **Charging**: core-hours (allocations in core-hours; BSC docs, undated).
- **Calibration**: EMOD3D only: 293 runs of the CyberShake NSHM 2022 pilot, 8-55
  nodes, exact nx ny nz nt (2025). SW4 has one 2 Hz calibration event in
  high_frequency_validation (2.893e-6 core-s per point x duration / spacing), not in
  the model. For SW4 here, transfer from Cascade (`new-cluster.md`).

## Queues and job limits (plan.py)

`model.json` `queue` holds, per machine, waits measured on LF jobs (excluding time spent
behind the campaign's own jobs, and impossible records) and the peak concurrent nodes of
campaigns of 20+ LF jobs, with dates. `plan.py`'s `MACHINES` holds the per-job shape limits.

| Machine | Waits (median / P90) | Peak concurrent nodes | Per-job shape used by plan.py |
|---|---|---|---|
| cascade | 0.6 h / 2.2 h (741 jobs, 15 campaigns, 2026-11-11..12-17) | 16-40 | 192 cores, 700 GB, up to 16 nodes, whole nodes |
| mahuika | 5.2 h / 34 h (101 jobs, 2 campaigns, 2026-11) | 14, and 2688 cores a user (QoS) | 164 cores, 320 GB, up to 10 nodes, 21 days |
| milan | none: use mahuika's | as mahuika | 124 cores, 440 GB, up to 10 nodes, 21 days |
| rch | 1 node 0.01 h / 2.4 h; 2 nodes 1.6 h / 16 h (41 jobs of the realtime workflow, 2026-10..12) | none measured: plan.py assumes 4 of the 9 nodes | 96 cores, 580 GB, up to 8 nodes, shared nodes |
| marenostrum5 | 0.03 h / 0.3 h (15 jobs, 2 campaigns) | none measured | 112 cores, 240 GB, up to 200 nodes, 72 h |

Queues change with load and season. Treat a queue sample older than about three months as
stale, and refit (calibrate.py) after any campaign on the machine.

## Machines with transferred fits

Record one entry here for each, with the transfer factor, its basis and its date. The same
entry goes in `model.json`'s `transfers` (see `new-cluster.md`).

### milan (REANNZ Mahuika, milan partition): SW4, transferred 2026-12-18

- **Hardware**: 2x EPYC 7713 (Zen 3, AVX2 only), 128 cores, 126 usable (2 for WEKA);
  55 x 512 GB (480 GB usable) + 8 x 1 TB nodes. docs.nesi.org.nz Hardware (source
  committed 2026-11-11), HPC3 differences (2026-10-13). Same Slurm, SMT and limits as
  genoa (10 nodes a job, 2688 cores a user).
- **Charging**: 0.9 RSU a core-hour + 0.1286 a GB-hour ("What is an allocation",
  2026-10-13). Docs don't say whether "core" is physical or sacct's logical CPU:
  check against a real job's charge.
- **Transfer**: `mahuika` (genoa) x 1.55, log-sd 0.4. Basis: STREAM triad a core,
  2x9654 674.8 GB/s (HPC Systems report, 2023-02-01) over the 9634's 168 cores = ~4.0
  GB/s (inferred) vs 2x7773X (same memory system as 7713) 332.6 GB/s / 128 = 2.6
  GB/s: 1.54. SPEChpc 2021 stencil codes (7763 vs 9654, Lenovo SR665, spec.org
  2021-09 / 2022-10) give 1.5-1.74 a core. No SW4/AWP/SeisSol measurements on either
  CPU were found. Replace with measured milan jobs as soon as any exist
  (`~/src/sw4/performance/ab-bench` has milan scripts but no results yet).
- **Build**: the genoa build (`sw4_target=hpc3-genoa`, `-march=znver4`) raises SIGILL
  on milan; rebuild with `sw4_target=hpc3-milan` (or `hpc3-portable`).
- **Shape**: SW4 at 4 cores a rank is 31 ranks a node (124 cores), vs 41 (164) on genoa.
- **Review by**: 2027-01-14 (platform migration).

