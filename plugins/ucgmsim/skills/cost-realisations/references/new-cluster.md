# Costing on a machine the model hasn't seen

Use this when the user names a machine (or partition) that has no fit for their
solver in `model.json`: a new cluster, Mahuika's milan nodes, SW4 on MareNostrum 5,
or anything after a platform change (Mahuika, January 2027). The model is
calibrated per machine because the same SW4 build costs 1.3x more per point-step
on Mahuika's genoa nodes than on Cascade's, although both are AMD Genoa. A transfer is
an informed guess, so label it as one and widen the cautious figure.

## 1. Research the machine: dispatch agents

Send research agents in parallel (Agent tool, general-purpose, with web search),
one per question below. Each takes the brief as written, with the machine's name
filled in. They report facts with source URLs and the source's own date, and they
keep the user's identity and project out of their queries.

**Agent A: hardware and site.**

> Public-web research, read only. Machine: <NAME> (<site>, <partition if known>).
> Report, each with source URL and the source's publication or last-updated date
> (or "undated" plus the access date): CPU model and sockets per node; physical
> cores per node and how many users can use; whether SMT is on and whether the scheduler counts
> logical or physical CPUs (and what `sacct` or PBS shows); memory channels x DDR
> speed; peak memory bandwidth per node and per physical core; a measured STREAM
> triad per node for this CPU (site, vendor or paper); node memory; node count;
> interconnect; scheduler; the job size, time and per-user limits; and what the site
> charges (core-hours, logical CPU-hours, node-hours, service units, whole-node
> exclusivity, memory charges) with the rate. Also note any announced migration or
> decommissioning. Separate site/vendor facts from inference. Under 600 words, tables.

**Agent B: evidence for the transfer.**

> Public-web research, read only. Find measured performance of 4th-order
> finite-difference elastic wave codes (SW4/sw4lite, AWP-ODC, EMOD3D, SeisSol for
> comparison) on <CPU of the machine> or its generation, and on <the anchor CPU:
> AMD EPYC 9654/9634 (Genoa) or Xeon 8480+>. I want grid-point updates per core-second
> or node-hour, or the ratio between the two CPUs; otherwise STREAM triad per core for
> both. Give source URLs with dates. Say plainly what you could not find. Under 400 words.

If the machine is a GPU system, also ask Agent B for SW4's GPU throughput (sw4 RAJA
or CUDA builds: points x steps per GPU-second). Core-hours don't describe a GPU
run. Cost it in GPU-hours, from the literature only, and say it is uncalibrated.

## 2. Transfer the fit

SW4 and EMOD3D are memory-bandwidth bound on CPUs. The evidence for SW4 is that a
V100 node ran 28x faster than a Broadwell node, against a 27x STREAM ratio
(Sjögreen et al. 2019). So transfer by **measured STREAM bandwidth per physical core**:

    factor = STREAM per core of the anchor / STREAM per core of the new machine
    mu_new = mu_anchor x factor     (for every frequency and topography group)

- **Anchor**: the calibrated machine with the most similar CPU and the solver's
  fit:
  - SW4: Cascade (Genoa, the best-calibrated SW4 machine). Use Mahuika's genoa
    nodes only for Mahuika's other partitions, because the same software stack carries over.
  - EMOD3D: Cascade for AMD, MareNostrum 5 for Intel.
- **Spread**: add log-sd 0.3 for the transfer (bandwidth explains most of the
  difference, not all: L3, clock and MPI stack add ±20-30%). Use 0.4 when one STREAM
  figure is inferred, not measured, or the CPU generations differ.
- If a user has a few jobs on the new machine (in the cylc monitor or from
  `sacct`), they beat any transfer. Size those runs' realisations, compute
  core-hours / point_steps, and record the geometric mean as the factor relative to the
  anchor, with log-sd from their spread. Better still, register the campaign in
  calibrate.py so the machine gets a fitted group.

Record the transfer, so the estimate uses it and the next session sees its date:

    scripts/record_transfer.py --machine milan --solver sw4 --from-machine mahuika \
        --factor 1.63 --log-sd 0.3 \
        --basis "STREAM/core genoa 4.4 vs milan 2.7 GB/s (inferred), Agent A 2026-12-18"

Then add a section for the machine to `clusters.md`, with the hardware, how it counts cores,
charging and dates, and list it in the summary table as "transferred".

## 3. Report it as a transfer

Say the machine is not calibrated, name the anchor and the factor's basis with its
date, and give central and cautious as usual (the cautious already carries the
wider spread). If the site charges something other than physical core-hours
(logical CPUs, node-hours of whole nodes, service units), convert at the end and
show the conversion.
