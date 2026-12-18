#!/usr/bin/env python3
"""Job shapes, walltime requests, lints and a campaign-duration projection for a costed batch.

    plan.py per_realisation.csv --machine cascade [--solver sw4] \
        [--nodes 8 --mem-gb-per-node 150 --time-limit-hours 12] \
        [--max-concurrent-jobs 10] [--target-hours 12] [--out plan.csv] [--json]

per_realisation.csv is estimate.py's --out. The optional --nodes/--cores, --mem-gb-per-node
and --time-limit-hours describe what the flow requests today (flow_shape.py); with them the
script lints that request and projects both it and the suggested shapes.

- **Shape**: nodes for memory (bytes per grid point x a margin for uneven ranks), then more
  nodes to finish within --target-hours at the cautious cost, up to the machine's per-job limit.
- **Walltime request**: max(1.25 x cautious wall, cautious + 0.5 h), rounded up to 0.5 h. Long
  enough that a slow job doesn't time out and re-run; no longer, because a hung job burns the
  whole limit and short limits backfill sooner.
- **Duration**: a Monte Carlo simulation of the campaign. Every job waits a queue time drawn
  from the waits measured on the machine (model.json `queue`), then runs when the campaign's
  concurrently running nodes fit under a cap: the cylc queue limit if given, else a peak
  drawn from past campaigns on that machine. Run times are lognormal around the central wall
  time with the fit's spread; failures re-run with the retry overhead's probability.
"""

from __future__ import annotations

import argparse
import csv
import heapq
import json
import math
import random
import statistics
import sys
from dataclasses import dataclass
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from estimate import Model  # noqa: E402


@dataclass(frozen=True)
class Machine:
    """What a job may use on a node; see references/clusters.md (checked 2026-12-18)."""

    cores_per_node: int  # physical cores a job uses on a node
    mem_gb_per_node: float  # memory a job may use on a node
    max_nodes: int  # the most nodes one job may have (site rule or practice)
    max_walltime_h: float | None
    user_core_cap: int | None = None  # the most cores a user may run at once
    whole_nodes: bool = False  # jobs get whole nodes, so memory within a node costs nothing extra
    default_cap_nodes: int | None = None  # concurrency cap when past campaigns don't show one


MACHINES = {
    # 192 cores, ~755 GiB: 700 GB a node leaves the OS room (validation_subduction's site rule).
    "cascade": Machine(192, 700.0, 16, None, whole_nodes=True),
    # genoa: 41 ranks x 4 = 164 of 166 usable cores; 320 GB as the small-magnitude campaign ran;
    # QoS: 5376 SMT CPUs = 2688 cores a user at once; 21 days a job.
    "mahuika": Machine(164, 320.0, 10, 504.0, 2688),
    "milan": Machine(124, 440.0, 10, 504.0, 2688),
    # RCH (UC): 9 shared nodes of 96 cores and 580 GB (the realtime flow's CORES_PER_NODE and
    # MEM_PER_NODE_GB, 2026-11); SW4 jobs spread over up to 8 nodes. No campaign has shown a
    # concurrency cap; assume about half the 9 nodes are ours.
    "rch": Machine(96, 580.0, 8, None, default_cap_nodes=4),
    "marenostrum5": Machine(112, 240.0, 200, 72.0, whole_nodes=True, default_cap_nodes=100),
}

#: Bytes a predicted grid point needs, and the margin a request adds over it.
#: SW4: 390 B a point SW4 reports (RCH, single precision), x1.12 for SW4's count over the
#: predicted one; x1.5 because a few ranks peak far above the rest (validation_subduction).
#: EMOD3D: create-e3d-par's own 4 x 31 bytes a point; x1.2.
BYTES_PER_POINT = {"sw4": 440.0, "emod3d": 124.0}
MEMORY_MARGIN = {"sw4": 1.5, "emod3d": 1.2}
Z90 = 1.2816
#: Walltime requests are rounded up to one of these (hours), so a class shares one limit.
WALLTIME_TIERS = [1, 2, 4, 6, 8, 12, 16, 24, 36, 48, 72, 96, 120, 168, 240, 336, 504]


def round_up(x: float, step: float = 0.5) -> float:
    return math.ceil(x / step - 1e-9) * step


def suggest(job: dict, machine: Machine, solver: str, target_h: float) -> dict:
    need = job["points"] * BYTES_PER_POINT[solver] / 1e9
    request = need * MEMORY_MARGIN[solver]
    n_mem = math.ceil(request / machine.mem_gb_per_node)
    n_time = math.ceil(job["cautious"] / (machine.cores_per_node * target_h))
    nodes = min(max(1, n_mem, n_time), machine.max_nodes)
    cores = nodes * machine.cores_per_node
    wall_k = job["cautious"] / cores
    limit = round_up(max(1.25 * wall_k, wall_k + 0.5))
    return {"nodes": nodes, "cores": cores, "mem_need_gb": need, "mem_request_gb": request,
            "mem_gb_per_node": round_up(request / nodes, 10), "fits_memory": n_mem <= machine.max_nodes,
            "wall_central_h": job["central"] / cores, "wall_cautious_h": wall_k, "walltime_h": limit}


def lint(jobs: list[dict], sug: list[dict], machine: Machine, solver: str, cur: dict, retry_p: float) -> list[str]:
    """Warnings about the current request (cur: nodes, cores, mem_gb_total, limit_h; any may be None)."""
    out = []
    cores, limit, mem = cur.get("cores"), cur.get("limit_h"), cur.get("mem_gb_total")
    if cores:
        wc = [j["central"] / cores for j in jobs]
        wk = [j["cautious"] / cores for j in jobs]
        if limit:
            certain = [j["name"] for j, w in zip(jobs, wc) if w > limit]
            risky = [j["name"] for j, w, w0 in zip(jobs, wk, wc) if w > 0.9 * limit and w0 <= limit]
            if certain:
                out.append(f"TIMEOUT: {len(certain)} jobs' central wall time exceeds the {limit:g} h limit on {cores} cores: "
                           f"they will time out and re-run (e.g. {', '.join(certain[:3])})")
            if risky:
                out.append(f"TIMEOUT RISK: {len(risky)} more jobs' cautious wall time is within 10% of the {limit:g} h limit")
            hang = [(w, j) for j, w in zip(jobs, wk) if limit > max(3 * w, w + 6)]
            if hang:
                med = statistics.median(w for w, _ in hang)
                excess = sum((limit - round_up(max(1.25 * w, w + 0.5))) * cores for w, _ in hang)
                out.append(f"LIMIT TOO LONG: {len(hang)} jobs request {limit:g} h but need at most {med:.1f} h (median, cautious). "
                           f"A hung job burns the whole limit, {limit * cores:,.0f} core-hours; right-sized limits would save "
                           f"~{retry_p * excess:,.0f} core-hours at the {retry_p:.0%} failure rate (up to {excess / len(hang):,.0f} "
                           "a hang), and short limits backfill sooner. Use the per-job walltimes in the plan")
        too_big = [(j, s) for j, s in zip(jobs, sug) if cores >= 2 * s["cores"] and j["central"] / cores < 2]
        if too_big:
            out.append(f"OVERSIZED: {len(too_big)} jobs request at least twice the cores they need and finish in under 2 h on them: "
                       "a big allocation queues longer, and SW4/EMOD3D lose parallel efficiency when thinly spread "
                       "(RCH lost 40% at 8 nodes). Use the smaller shapes in the plan")
        thin = [j for j, s in zip(jobs, sug) if cores < s["mem_request_gb"] / machine.mem_gb_per_node * machine.cores_per_node]
        if thin and not mem:
            out.append(f"MEMORY: {len(thin)} jobs need more nodes for memory than the {cores} cores give")
    if mem:
        oom = [j["name"] for j, s in zip(jobs, sug) if s["mem_need_gb"] * 1.1 > mem]
        tight = [j["name"] for j, s in zip(jobs, sug) if s["mem_request_gb"] > mem and s["mem_need_gb"] * 1.1 <= mem]
        if oom:
            out.append(f"OUT OF MEMORY: {len(oom)} jobs need more than the {mem:,.0f} GB requested (e.g. {', '.join(oom[:3])})")
        if tight:
            out.append(f"MEMORY TIGHT: {len(tight)} jobs are within the {MEMORY_MARGIN[solver]}x margin of the {mem:,.0f} GB requested")
        waste = [s for s in sug if mem > 3 * s["mem_request_gb"]] if not machine.whole_nodes else []
        if waste:
            out.append(f"MEMORY OVER-REQUESTED: {len(waste)} jobs request over 3x the memory they need"
                       + ("; Mahuika charges 0.2 RSU a GB-hour requested" if machine.user_core_cap else
                          "; on shared nodes it holds memory others could use"))
    cks = sorted(j["cautious"] for j in jobs)
    if len(cks) >= 10 and cores:
        p10, p90 = cks[len(cks) // 10], cks[9 * len(cks) // 10]
        if p90 > 4 * p10:
            out.append(f"ONE SHAPE FOR MIXED SIZES: job costs span {p90 / p10:.0f}x (p10-p90) on one shape. "
                       "Size classes (like the large-magnitude flow's small/medium/large/x_large) or a per-event broadcast "
                       "would keep small jobs small and big jobs within their limit")
    big = [j["name"] for j, s in zip(jobs, sug) if not s["fits_memory"]]
    if big:
        out.append(f"DOES NOT FIT: {len(big)} jobs need more than {machine.max_nodes} nodes' memory: {', '.join(big[:5])}")
    if machine.max_walltime_h:
        over = [j["name"] for j, s in zip(jobs, sug) if s["walltime_h"] > machine.max_walltime_h]
        if over:
            out.append(f"OVER THE SITE LIMIT: {len(over)} jobs need more than {machine.max_walltime_h:g} h even at "
                       f"{machine.max_nodes} nodes: they need checkpointing or a larger job size")
    return out


def _wait(rng: random.Random, q: list[float]) -> float:
    if not q:
        return 0.0
    x = rng.random() * (len(q) - 1)
    i = int(x)
    return q[i] + (q[min(i + 1, len(q) - 1)] - q[i]) * (x - i)


def waits_for(qm: dict | None, nodes: int) -> list[float]:
    """The wait quantiles for a request of this many nodes: its size bucket's, else the machine's."""
    if not qm:
        return []
    for name, lo, hi in (("1", 1, 1), ("2-3", 2, 3), ("4-7", 4, 7), ("8+", 8, 10**6)):
        if lo <= nodes <= hi and name in qm.get("wait_quantiles_by_nodes", {}):
            return qm["wait_quantiles_by_nodes"][name]["quantiles_h"]
    return qm["wait_quantiles_h"]


def simulate(jobs: list[tuple[int, float, float]], cap_nodes: int, waits: list[float] | dict[int, list[float]],
             max_jobs: int | None, fail_p: float, rng: random.Random) -> float:
    """Hours from submitting the first job to the last finishing. jobs: (nodes, median wall h, log-sd).

    waits: wait quantiles, or a map from a job's nodes to its quantiles.
    """
    wq = (lambda i: waits.get(jobs[i][0], [])) if isinstance(waits, dict) else (lambda i: waits)
    pending = list(range(len(jobs)))
    pending.reverse()
    events: list[tuple[float, int, str, int]] = []
    seq = 0
    eligible: list[int] = []
    free, in_flight, t = cap_nodes, 0, 0.0

    def push(time: float, kind: str, i: int) -> None:
        nonlocal seq
        seq += 1
        heapq.heappush(events, (time, seq, kind, i))

    def submit() -> None:
        nonlocal in_flight
        while pending and (max_jobs is None or in_flight < max_jobs):
            i = pending.pop()
            in_flight += 1
            push(t + _wait(rng, wq(i)), "eligible", i)

    def start() -> None:
        nonlocal free
        for i in list(eligible):
            n, med, sd = jobs[i]
            # A job bigger than the cap runs alone rather than never.
            if n <= free or free == cap_nodes:
                free -= n
                eligible.remove(i)
                dur = med * math.exp(sd * rng.gauss(0, 1))
                if rng.random() < fail_p:
                    push(t + dur * rng.random(), "failed", i)
                else:
                    push(t + dur, "done", i)

    submit()
    while events:
        t, _, kind, i = heapq.heappop(events)
        if kind == "eligible":
            eligible.append(i)
        elif kind == "done":
            free += jobs[i][0]
            in_flight -= 1
        else:  # failed: resubmit, waiting in the queue again
            free += jobs[i][0]
            push(t + _wait(rng, wq(i)), "eligible", i)
        start()
        submit()
    return t


def project(shapes: list[int], jobs: list[dict], machine: Machine, qm: dict | None, cap: int | None,
            max_jobs: int | None, fail_p: float, sims: int, seed: int) -> dict:
    rng = random.Random(seed)
    spec = []
    for n, j in zip(shapes, jobs):
        cores = n * machine.cores_per_node
        sd = max(0.05, math.log(j["cautious"] / j["central"]) / Z90) if j["central"] > 0 else 0.1
        spec.append((n, j["central"] / cores, sd))
    waits = {n: waits_for(qm, n) for n in set(shapes)}
    peaks = qm["peak_nodes"] if qm else []
    if len(peaks) < 2 and machine.default_cap_nodes:
        # An assumed cap is uncertain: draw it from half to 1.5x the assumption, so the P10-P90
        # range shows that, instead of a fixed cap's false precision.
        d = machine.default_cap_nodes
        peaks = list(range(max(1, d // 2), math.ceil(1.5 * d) + 1))
    user_cap = machine.user_core_cap // machine.cores_per_node if machine.user_core_cap else None
    days = []
    for _ in range(sims):
        c = cap or (rng.choice(peaks) if peaks else (user_cap or 10**6))  # peaks: campaigns of 20+ LF jobs
        if user_cap:
            c = min(c, user_cap)
        days.append(simulate(spec, c, waits, max_jobs, fail_p, rng) / 24)
    days.sort()
    q = lambda p: days[min(len(days) - 1, int(p * len(days)))]  # noqa: E731
    return {"p10_days": q(0.1), "p50_days": q(0.5), "p90_days": q(0.9)}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("per_realisation", type=Path, help="estimate.py --out")
    parser.add_argument("--machine", required=True)
    parser.add_argument("--solver", choices=["sw4", "emod3d"], default="sw4")
    parser.add_argument("--nodes", type=int, help="nodes the flow requests per LF job today")
    parser.add_argument("--cores", type=int, help="physical cores the flow requests per LF job (instead of --nodes)")
    parser.add_argument("--mem-gb-per-node", type=float, help="memory the flow requests per node")
    parser.add_argument("--mem-gb", type=float, help="memory the flow requests per job (instead of per node)")
    parser.add_argument("--time-limit-hours", type=float)
    parser.add_argument("--target-hours", type=float, default=12.0, help="wall time to size suggested shapes for")
    parser.add_argument("--max-concurrent-jobs", type=int, help="the flow's cylc queue limit on LF jobs")
    parser.add_argument("--max-concurrent-nodes", type=int, help="override the concurrency cap drawn from past campaigns")
    parser.add_argument("--sims", type=int, default=300)
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--model", type=Path, default=HERE.parent / "references" / "model.json")
    parser.add_argument("--out", type=Path, help="per-job CSV with suggested shape and walltime")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()

    machine = MACHINES.get(args.machine)
    if machine is None:
        raise SystemExit(f"no node description for {args.machine!r}: add it to MACHINES (and references/clusters.md)")
    model = Model(args.model)
    rows = list(csv.DictReader(args.per_realisation.open()))
    if not rows or not rows[0].get("points"):
        raise SystemExit(f"{args.per_realisation} has no points column: rerun estimate.py --out with this version")
    jobs = [{"name": r["realisation"], "points": float(r["points"]), "central": float(r["central_core_hours"]),
             "cautious": float(r["cautious_core_hours"])} for r in rows]
    sug = [suggest(j, machine, args.solver, args.target_hours) for j in jobs]
    oh = model.overheads(args.solver, args.machine) if args.machine in model.machines() else {"retry": (0.05, 0.1)}
    fail_p = min(0.5, oh["retry"][0])

    cur_nodes = args.nodes or (math.ceil(args.cores / machine.cores_per_node) if args.cores else None)
    cur = {"nodes": cur_nodes, "cores": args.cores or (cur_nodes * machine.cores_per_node if cur_nodes else None),
           "limit_h": args.time_limit_hours,
           "mem_gb_total": args.mem_gb or (args.mem_gb_per_node * cur_nodes if args.mem_gb_per_node and cur_nodes else None)}
    lints = lint(jobs, sug, machine, args.solver, cur, fail_p)

    queues = model.raw.get("queue", {})
    qm = queues.get(args.machine)
    if qm is None:  # a transferred machine shares its anchor's queue (milan: Mahuika's)
        anchor = next((t["from_machine"] for t in model.raw.get("transfers", []) if t["machine"] == args.machine), None)
        qm = queues.get(anchor)
    proj = {"suggested": project([s["nodes"] for s in sug], jobs, machine, qm, args.max_concurrent_nodes,
                                 args.max_concurrent_jobs, fail_p, args.sims, args.seed)}
    if cur_nodes:
        proj["current"] = project([cur_nodes] * len(jobs), jobs, machine, qm, args.max_concurrent_nodes,
                                  args.max_concurrent_jobs, fail_p, args.sims, args.seed)

    # Classes by nodes and walltime tier, so a job capped at the node limit doesn't inherit the
    # longest job's limit (12 of the subduction pilot's 17 sit at 10 nodes on milan, 15-70 h).
    classes: dict[tuple, dict] = {}
    for s_ in sug:
        tier = next((t for t in WALLTIME_TIERS if s_["walltime_h"] <= t), round_up(s_["walltime_h"], 24))
        c = classes.setdefault((s_["nodes"], tier), {"nodes": s_["nodes"], "cores": s_["cores"], "jobs": 0,
                                                     "walltime_h": tier, "mem_gb_per_node": 0.0})
        c["jobs"] += 1
        c["mem_gb_per_node"] = max(c["mem_gb_per_node"], s_["mem_gb_per_node"])
    if not qm:
        queue_basis = "no queue data for this machine: waits taken as zero, so the duration is a lower bound"
    else:
        if args.max_concurrent_nodes:
            cap_text = "given"
        elif machine.default_cap_nodes and len(qm["peak_nodes"]) < 2:
            cap_text = (f"assumed {machine.default_cap_nodes // 2}-{math.ceil(1.5 * machine.default_cap_nodes)} nodes "
                        "(no measured cap)")
        else:
            cap_text = "drawn from past campaigns' peaks " + str(sorted(qm["peak_nodes"]))
        queue_basis = (f"queue waits from {qm['n_waits']} jobs in {len(qm['campaigns'])} campaigns, "
                       f"{qm['first']}..{qm['last']}; concurrency cap {cap_text}")
    summary = {"machine": args.machine, "solver": args.solver, "jobs": len(jobs), "classes": sorted(classes.values(), key=lambda c: (c["nodes"], c["walltime_h"])),
               "lints": lints, "duration": proj, "queue_basis": queue_basis, "failure_probability": fail_p,
               "max_concurrent_jobs": args.max_concurrent_jobs}
    if machine.default_cap_nodes and (not qm or len(qm["peak_nodes"]) < 2) and not args.max_concurrent_nodes:
        summary["cap_warning"] = (f"no campaign on {args.machine} has shown a concurrency cap: assumed "
                                  f"{machine.default_cap_nodes} nodes at once; pass --max-concurrent-nodes if you know it")
    if qm and len(qm["campaigns"]) < 3:
        summary["queue_warning"] = f"only {len(qm['campaigns'])} campaign(s) of queue data on {args.machine}: treat the duration as rough"
    if args.out:
        with args.out.open("w", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=["realisation", "nodes", "cores", "mem_gb_per_node", "walltime_h",
                                               "wall_central_h", "wall_cautious_h", "mem_need_gb"])
            w.writeheader()
            for j, s in zip(jobs, sug):
                w.writerow({"realisation": j["name"], **{k: (round(s[k], 2) if isinstance(s[k], float) else s[k])
                                                         for k in w.fieldnames[1:]}})
    if args.json:
        print(json.dumps(summary, indent=1))
        return
    print(f"{len(jobs)} {args.solver.upper()} LF jobs on {args.machine}: suggested shapes "
          f"(memory first, then enough nodes to finish within {args.target_hours:g} h at the cautious cost)")
    print(f"  {'nodes':>5} {'cores':>6} {'jobs':>5} {'walltime':>9} {'mem/node':>9}")
    for c in summary["classes"]:
        print(f"  {c['nodes']:5d} {c['cores']:6d} {c['jobs']:5d} {c['walltime_h']:8.1f}h {c['mem_gb_per_node']:7.0f}GB")
    if lints:
        print("Lints on the current request:" if cur_nodes else "Lints:")
        for line in lints:
            print(f"  - {line}")
    elif cur_nodes:
        print("Lints: none, the current request looks right for these jobs")
    print("Campaign duration (submit first to last finished), P10 / P50 / P90 days:")
    for k, p in proj.items():
        print(f"  {k:9s} {p['p10_days']:6.1f} / {p['p50_days']:6.1f} / {p['p90_days']:6.1f}")
    print(f"  basis: {queue_basis}; failures re-run at p={fail_p:.2f}"
          + (f"; at most {args.max_concurrent_jobs} LF jobs in flight" if args.max_concurrent_jobs else ""))
    for k in ("queue_warning", "cap_warning"):
        if summary.get(k):
            print(f"  warning: {summary[k]}")


if __name__ == "__main__":
    main()
