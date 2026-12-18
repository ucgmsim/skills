#!/usr/bin/env python3
"""Refit the cost model from the cylc monitor and the campaigns' realisations.

    calibrate.py --token-file PATH [--src ~/src] [--out-dir ../references]

Maintainers only: it needs the monitor's read token (ask the user for it) and
local checkouts of the campaigns registered in SOURCES (paths under --src).
Writes references/model.json and references/calibration_runs.csv.

The model: physical core-hours of one low-frequency job = mu x point_steps,
point_steps as sizing.py predicts it from the realisation (the same measure the
estimate uses), fitted per (solver, machine, frequency, topography). Per group:
the geometric mean of mu (central) and its 90th percentile (cautious), log-sd,
n, the dates of the first and last calibrating job, and the campaigns. Fitting
on the predicted size, not SW4's own grid counts, puts the size-prediction
error into the spread, where the cautious figure takes it.

Plus, per (solver, machine), from the calibrating workflows: the core-hours of
failed LF jobs over succeeded ones (`retry_overhead`) and the core-hours of every
non-LF task over the LF (`other_tasks`), median (central) and largest (cautious).

To register a new campaign: add a Source with its monitor workflow, LF task
names, and a function from a job (cycle, name) to its realisation JSON.
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
import math
import re
import statistics
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import monitor  # noqa: E402
import sizing  # noqa: E402

LF = re.compile(r"^(sw4|emod3d)")


@dataclass
class Source:
    workflow: str  # monitor workflow id; a trailing * matches a prefix
    solver: str
    machine: str
    frequency: str
    lf_tasks: Callable[[str], bool]
    realisation: Callable[[dict], Path | None]  # job row -> realisation path
    topography: bool | None = None  # override the realisation's
    note: str = ""


def lines(path: Path) -> list[list[str]]:
    return [l.split() for l in path.read_text().splitlines() if l.strip() and not l.startswith("#")]


def by_cycle(events_txt: Path, layout: Callable[[str], Path]) -> Callable[[dict], Path | None]:
    events = lines(events_txt)

    def f(job: dict) -> Path | None:
        i = int(job["cycle"]) - 1
        return layout(events[i][0]) if 0 <= i < len(events) else None

    return f


def by_event_suffix(layout: Callable[[str], Path]) -> Callable[[dict], Path | None]:
    def f(job: dict) -> Path | None:
        m = re.match(r"emod3d_(?:small|medium|large|x_large)_(.*?)(?:_R\d+)?$", job["name"])
        if not m:
            return None
        p = layout(m[1])
        if p.exists():
            return p
        # Event directories sometimes differ from task names in case (lake_Grassmere_...).
        parent = p.parent.parent if p.name == "realisation.json" else p.parent
        for d in parent.iterdir() if parent.is_dir() else []:
            if d.name.lower() == m[1].lower() and (d / p.name).exists():
                return d / p.name
        return None

    return f


def sources(src: Path) -> list[Source]:
    topo = src / "topography_runs"
    small = src / "validation_small_magnitude"
    subd = src / "validation_subduction"
    large = src / "Validation_Large_Magnitude"
    return [
        Source("topography_runs/events/run2", "sw4", "cascade", "1Hz", lambda n: n == "sw4_topo",
               by_cycle(topo / "events/events.txt", lambda e: topo / "events" / e / "R1/realisation.json"),
               note="topography paper, 81 events, 8 nodes x 384 ranks x 4 threads"),
        Source("topography_runs/events/run3", "sw4", "cascade", "1Hz", lambda n: n == "sw4_notopo",
               by_cycle(topo / "events/events.txt", lambda e: topo / "events" / e / "R1/realisation.json"),
               topography=False, note="topography paper, squashed surrogate (no topography)"),
        Source("subduction_validation/pilot/run1", "sw4", "cascade", "1Hz", lambda n: n == "sw4",
               by_cycle(subd / "pilot/events.txt", lambda e: subd / "pilot" / e / "realisation.json"),
               note="subduction pilot, 17 events incl. Mw 7.5 interface and Mw 8.15 slab"),
        Source("small_mag_crustal/run2", "sw4", "mahuika", "1Hz", lambda n: n == "sw4",
               by_cycle(small / "realisations/crustal/events.txt",
                        lambda e: small / "realisations/crustal" / e / "realisation.json"),
               note="small-magnitude crustal validation, Mw 3.5-5.1, 1-3 genoa nodes"),
        Source("full_run_2026_12_10_small_mag_crust_v8/run1", "emod3d", "cascade", "100m", LF.match,
               by_event_suffix(lambda e: small / "realisations/crustal" / e / "realisation.json"),
               note="small-magnitude EMOD3D (v8), domains from the crustal realisations at h = 0.1 km"),
        Source("test_2026_12_09_small_mag_crust_v8/run1", "emod3d", "cascade", "100m", LF.match,
               by_event_suffix(lambda e: small / "realisations/crustal" / e / "realisation.json")),
        *[
            Source(w, "emod3d", "cascade", "100m", LF.match,
                   by_event_suffix(lambda e, large=large: large / "events" / e / "realisation.json"),
                   note="large-magnitude validation, 11 realisations an event")
            for w in (
                "ChCh_5p8_Beavan_2012_3631359/run2", "ChCh_6p0_Beavan_2012_3528839/run1",
                "ChCh_6p2_Beavan_2012_3468575/run1", "Cook_Strait_2013p543824/run1",
                "Dusky_Sound_Beavan_3124785/run1", "Fiordland_USGS_2103645/run2",
                "Te_Araroa_Kubota_2016p661332/run1", "Kaikoura_Bradley_BF25_2016p858000/run1",
                "Lake_Grassmere_2013p613797/run1",
            )
        ],
    ]


def stats(values: list[float]) -> dict:
    values = sorted(values)
    logs = [math.log(v) for v in values]
    n = len(values)
    return {
        "n": n,
        "central": math.exp(statistics.fmean(logs)),
        "cautious": values[round(0.9 * (n - 1))],
        "p10": values[round(0.1 * (n - 1))],
        "log_sd": statistics.pstdev(logs) if n > 1 else None,
    }


def offline_runs(src: Path, mn5_csv: Path | None, rch_jobs: dict | None = None) -> list[dict]:
    """Runs recorded outside the monitor: MN5 EMOD3D (exact grids), and RCH SW4.

    RCH runs are whole jobs where the monitor has the job (rch_jobs: (workflow, cycle, task) to
    run seconds), else time stepping only.
    """
    rows = []
    rch_jobs = rch_jobs or {}
    mn5 = mn5_csv
    if mn5 and mn5.exists():
        for r in csv.DictReader(mn5.open()):
            ps = float(r["nx"]) * float(r["ny"]) * float(r["nz"]) * float(r["nt"])
            rows.append({"campaign": "cs_nshm_2022 pilot (MN5)", "solver": "emod3d", "machine": "marenostrum5",
                         "frequency": "100m", "topography": "", "event": r["rupture_id"], "point_steps": ps,
                         "core_hours": float(r["core_hours"]), "time": "2025", "note": "exact nx ny nz nt"})
    prior = src / "darfield_rupture_gen_validation/etc/sw4_runs_prior.jsonl"
    if prior.exists():
        for line in prior.read_text().splitlines():
            r = json.loads(line)
            if r.get("site") != "nesi" or not r.get("stepping_s"):
                continue
            s = sizing.SW4_DEFAULTS.get(r["defaults_version"])
            if not s:
                continue
            size = sizing.sw4_size_from(r["extent_x_km"], r["extent_y_km"], r["depth_km"], r["duration_s"], s,
                                        r["topography"])
            # Today's SW4: its paged station file (ucgmsim/sw4#15) costs 0.55 ms a station, not the
            # ~48 ms these runs spent, so charge stepping + input + paged stations, not their wall time.
            seconds = r["stepping_s"] + r.get("read_s", 0.0) + 0.55e-3 * r.get("stations", 0)
            rows.append({"campaign": "topography_runs/events_0p5Hz (NeSI, darfield prior)", "solver": "sw4",
                         "machine": "mahuika", "frequency": r["defaults_version"].removeprefix("26.7."),
                         "topography": r["topography"], "event": r["run"], "point_steps": size["point_steps"],
                         "core_hours": r["cores"] * seconds / 3600, "time": "2026-09",
                         "note": "stepping + input + paged station file (0.55 ms/station); refinements now 800 m deep"})
    seen = set()
    for path in (src / "realtime_simulation_workflow/.claude/backcatalogue_cost/data/rch_sw4_runs.jsonl",
                 src / "realtime_simulation_workflow/etc/sw4_runs.jsonl"):
        if not path.exists():
            continue
        for line in path.read_text().splitlines():
            r = json.loads(line)
            key = (r.get("event"), r.get("cycle"), r.get("defaults_version"), r.get("recorded"))
            if key in seen or not r.get("completed") or not r.get("timestep_wall_s"):
                continue
            seen.add(key)
            version = r.get("defaults_version") or "26.7.1Hz"
            s = sizing.SW4_DEFAULTS.get(version)
            if not s:
                continue
            size = sizing.sw4_size_from(r["extent_x_km"], r["extent_y_km"], r["depth_km"], r["duration_s"], s)
            task = "sw4_" + version.removeprefix("26.7.").removesuffix("Hz").replace(".", "_") + "hz"
            run_s = rch_jobs.get((r.get("workflow"), str(r.get("cycle")), task))
            # The record's cores, not the monitor's: early cycles list only the batch step's 4.
            seconds, note = (run_s, "whole job (monitor run time)") if run_s else (r["timestep_wall_s"], "time stepping only")
            rows.append({"campaign": "realtime (RCH)", "solver": "sw4", "machine": "rch",
                         "frequency": version.removeprefix("26.7."), "topography": True, "event": r.get("event"),
                         "point_steps": size["point_steps"], "core_hours": r["cores"] * seconds / 3600,
                         "time": (r.get("recorded") or "")[:10], "note": note})
    return rows


def _ts(s: str | None) -> float | None:
    if not s:
        return None
    return dt.datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()


#: Cores per node as the monitor lists them (Cascade's PBS counts SMT threads).
LISTED_CORES_PER_NODE = {"cascade": 384, "mahuika": 166, "marenostrum5": 112}


#: Request sizes the queue waits are kept by.
NODE_BUCKETS = [("1", 1, 1), ("2-3", 2, 3), ("4-7", 4, 7), ("8+", 8, 10**6)]


def queue_model(url: str, tok: str) -> dict:
    """Per machine: queue waits not caused by the campaign's own jobs, and campaigns' peak concurrency.

    A job's wait counts as the cluster's (not the campaign's) when fewer than the campaign's peak - 1
    of its LF jobs were running at its submission: otherwise it was queueing behind its siblings,
    which the simulation in plan.py models itself through the concurrency cap.
    """
    jobs = monitor.query(url, tok, "select workflow, platform, time_submit, time_run, time_run_exit, queue_s, "
                                   "nodes, cores from jobs where (name like 'sw4%' or name like 'emod3d%') "
                                   "and time_submit is not null")
    camp: dict[tuple, list] = {}
    for j in jobs:
        machine = j["platform"]
        if machine not in ("cascade", "mahuika", "rch", "marenostrum5"):
            continue
        j["ts"], j["tr"], j["te"] = _ts(j["time_submit"]), _ts(j["time_run"]), _ts(j["time_run_exit"])
        # The monitor leaves nodes empty for some PBS jobs: infer from cores as the scheduler lists them.
        if not j["nodes"] and j["cores"]:
            j["nodes"] = math.ceil(j["cores"] / LISTED_CORES_PER_NODE.get(machine, j["cores"]))
        camp.setdefault((machine, j["workflow"]), []).append(j)
    out: dict[str, dict] = {}
    for (machine, workflow), js in camp.items():
        runs = [j for j in js if j["tr"] and j["te"]]
        if len(js) < 5 or not runs:
            continue
        events = sorted([(j["tr"], 1, j["nodes"] or 1) for j in runs] + [(j["te"], -1, j["nodes"] or 1) for j in runs])
        n_jobs = n_nodes = peak_jobs = peak_nodes = 0
        for _, d, nodes in events:
            n_jobs += d
            n_nodes += d * nodes
            peak_jobs, peak_nodes = max(peak_jobs, n_jobs), max(peak_nodes, n_nodes)
        m = out.setdefault(machine, {"waits_h": [], "peak_nodes": [], "peak_jobs": [], "campaigns": [],
                                     "first": None, "last": None})
        span_s = max(j["te"] for j in runs) - min(j["ts"] for j in js)
        for j in js:
            # A wait longer than the campaign itself is a bad record (requeued, held): skip it.
            if j["queue_s"] is None or j["queue_s"] > span_s or not j["tr"]:
                continue
            live = [k for k in runs if k["tr"] <= j["ts"] < k["te"]]
            # Not waiting on its own campaign: room under both its peak jobs and its peak nodes.
            if len(live) < peak_jobs - 1 and sum(k["nodes"] or 1 for k in live) + (j["nodes"] or 1) <= peak_nodes:
                m["waits_h"].append((j["queue_s"] / 3600, j["nodes"] or 1))
        # Campaigns of fewer than 20 LF jobs rarely reach the machine's cap: keep their waits, not their peaks.
        if len(js) >= 20:
            m["peak_nodes"].append(peak_nodes)
            m["peak_jobs"].append(peak_jobs)
        m["campaigns"].append(workflow)
        day = dt.datetime.fromtimestamp(min(j["ts"] for j in js), dt.timezone.utc).date().isoformat()
        m["first"] = min(m["first"] or day, day)
        last = dt.datetime.fromtimestamp(max(j["te"] for j in runs), dt.timezone.utc).date().isoformat()
        m["last"] = max(m["last"] or last, last)
    def quantiles(w: list[float]) -> list[float]:
        # 21 quantiles (0, 5, ..., 100 %) of the wait in hours: plan.py samples by inverse CDF.
        w = sorted(w)
        return [round(w[min(len(w) - 1, round(q / 20 * (len(w) - 1)))], 3) for q in range(21)] if w else []

    for m in out.values():
        pairs = m.pop("waits_h")
        m["n_waits"] = len(pairs)
        m["wait_quantiles_h"] = quantiles([w for w, _ in pairs])
        # Bigger requests wait longer (RCH: 96 cores start at once, 192 cores on 2 nodes wait hours).
        m["wait_quantiles_by_nodes"] = {}
        for name, lo, hi in NODE_BUCKETS:
            w = [x for x, n in pairs if lo <= n <= hi]
            if len(w) >= 10:
                m["wait_quantiles_by_nodes"][name] = {"n": len(w), "quantiles_h": quantiles(w)}
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--token-file")
    parser.add_argument("--url")
    parser.add_argument("--src", type=Path, default=Path("~/src").expanduser())
    parser.add_argument("--mn5-csv", type=Path, default=HERE.parent / "references/data/mn5_emod3d_cs_nshm_2022_pilot.csv",
                        help="CyberShake NSHM 2022 pilot EMOD3D timings on MareNostrum 5 (vendored, 293 runs, 2025)")
    parser.add_argument("--out-dir", type=Path, default=HERE.parent / "references")
    args = parser.parse_args()
    tok, url = monitor.token(args), monitor.base_url(args)

    runs, overheads = [], {}
    for source in sources(args.src):
        jobs = monitor.query(url, tok, "select workflow, name, cycle, submit_num, state, cores, run_s, platform, "
                                       "time_run from jobs where workflow = '" + source.workflow + "'")
        if not jobs:
            print(f"{source.workflow}: no jobs in the monitor", file=sys.stderr)
            continue
        lf_ok = lf_failed = other = 0.0
        matched = 0
        for j in jobs:
            ch = (j["cores"] or 0) * monitor.physical(j) * (j["run_s"] or 0) / 3600
            if not source.lf_tasks(j["name"]):
                other += ch
                continue
            if j["state"] in ("failed", "submit-failed"):
                lf_failed += ch
                continue
            if j["state"] != "succeeded":
                continue  # still queued or running: neither a cost sample nor a failure yet
            lf_ok += ch
            path = source.realisation(j)
            if not path or not path.exists():
                continue
            realisation = json.loads(path.read_text())
            if source.solver == "sw4":
                size = sizing.sw4_size(realisation, source.topography)
            else:
                size = sizing.emod3d_size(realisation, 0.1)
            matched += 1
            runs.append({"campaign": source.workflow, "solver": source.solver, "machine": source.machine,
                         "frequency": source.frequency,
                         "topography": size.get("topography", "") if source.solver == "sw4" else "",
                         "event": path.parent.name, "point_steps": size["point_steps"], "core_hours": ch,
                         "time": (j["time_run"] or "")[:10], "note": source.note})
        print(f"{source.workflow}: {matched} LF jobs sized", file=sys.stderr)
        if lf_ok:
            overheads.setdefault((source.solver, source.machine), []).append(
                {"workflow": source.workflow, "lf_ok": lf_ok, "lf_failed": lf_failed, "other": other,
                 "retry_overhead": lf_failed / lf_ok, "other_tasks": other / lf_ok})
    rch = monitor.query(url, tok, "select workflow, cycle, name, run_s from jobs where platform = 'rch' "
                                  "and name like 'sw4%' and state = 'succeeded'")
    runs += offline_runs(args.src, args.mn5_csv, {(j["workflow"], str(j["cycle"]), j["name"]): j["run_s"] for j in rch})
    # RCH's overheads from the realtime workflow (its jobs aren't sized through a Source). Its other
    # tasks include container builds and movies, so they overstate a batch's; its failures are real.
    # From 2026-11-05 on: the bring-up before it (OpenMP and launcher crashes) isn't a batch's failure rate.
    rt = monitor.query(url, tok, "select name, state, cores, run_s from jobs where workflow = 'realtime/run1' "
                                 "and time_submit >= '2026-11-05'")
    rt_ok = sum((j["cores"] or 0) * (j["run_s"] or 0) / 3600 for j in rt if j["name"].startswith("sw4") and j["state"] == "succeeded")
    rt_failed = sum((j["cores"] or 0) * (j["run_s"] or 0) / 3600 for j in rt
                    if j["name"].startswith("sw4") and j["state"] == "failed")
    rt_other = sum((j["cores"] or 0) * (j["run_s"] or 0) / 3600 for j in rt if not j["name"].startswith("sw4"))
    if rt_ok:
        overheads.setdefault(("sw4", "rch"), []).append(
            {"workflow": "realtime/run1", "lf_ok": rt_ok, "lf_failed": rt_failed, "other": rt_other,
             "retry_overhead": rt_failed / rt_ok, "other_tasks": rt_other / rt_ok})
    for r in runs:
        r["mu"] = r["core_hours"] / r["point_steps"]
    # Drop runs over 3x their group's median (RCH launcher/NUMA misconfigurations ran 5-20x slow),
    # as realtime_simulation_workflow/bin/sw4_cost_model.py does; report what was dropped.
    medians: dict[tuple, float] = {}
    for key in {(r["solver"], r["machine"], r["frequency"], str(r["topography"])) for r in runs}:
        medians[key] = statistics.median(
            r["mu"] for r in runs if (r["solver"], r["machine"], r["frequency"], str(r["topography"])) == key)
    dropped = [r for r in runs if r["mu"] > 3 * medians[(r["solver"], r["machine"], r["frequency"], str(r["topography"]))]]
    for r in dropped:
        print(f"dropped outlier: {r['campaign']} {r['event']} mu {r['mu']:.3g}", file=sys.stderr)
    runs = [r for r in runs if r not in dropped]

    groups: dict[tuple, list[dict]] = {}
    for r in runs:
        groups.setdefault((r["solver"], r["machine"], r["frequency"], str(r["topography"])), []).append(r)
    model_groups = []
    for (solver, machine, freq, topo), rs in sorted(groups.items()):
        times = sorted(r["time"] for r in rs if r["time"])
        model_groups.append({
            "solver": solver, "machine": machine, "frequency": freq,
            "topography": {"True": True, "False": False}.get(topo),
            **stats([r["mu"] for r in rs]),
            "point_steps_range": [min(r["point_steps"] for r in rs), max(r["point_steps"] for r in rs)],
            "first_job": times[0] if times else None, "last_job": times[-1] if times else None,
            "campaigns": sorted({r["campaign"] for r in rs}),
            "notes": sorted({r["note"] for r in rs if r["note"]}),
        })
    model_overheads = []
    for (solver, machine), ws in sorted(overheads.items()):
        # Central: pooled over the campaigns (failed LF core-hours / succeeded); cautious: the
        # 90th percentile across campaigns; worst: the worst campaign, for the record.
        ok = sum(w["lf_ok"] for w in ws)
        retry = sorted(w["retry_overhead"] for w in ws)
        other = sorted(w["other_tasks"] for w in ws)
        p90 = lambda v: v[round(0.9 * (len(v) - 1))]
        model_overheads.append({
            "solver": solver, "machine": machine, "n_workflows": len(ws),
            "workflows": [{k: (round(v, 4) if isinstance(v, float) else v) for k, v in w.items()} for w in ws],
            "retry_overhead": {"central": sum(w["lf_failed"] for w in ws) / ok, "cautious": p90(retry),
                               "worst": retry[-1]},
            "other_tasks": {"central": sum(w["other"] for w in ws) / ok, "cautious": p90(other), "worst": other[-1]},
        })
    previous = args.out_dir / "model.json"
    old_model = json.loads(previous.read_text()) if previous.exists() else {}
    transfers = old_model.get("transfers", [])
    # Keep fits this refit had no data for (e.g. MN5 without --mn5-csv), marked as carried forward.
    refitted = {(g["solver"], g["machine"]) for g in model_groups}
    for g in old_model.get("groups", []):
        if (g["solver"], g["machine"]) not in refitted:
            g.setdefault("notes", "")
            if "carried forward" not in g["notes"]:
                g["notes"] = (g["notes"] + "; " if g["notes"] else "") + f"carried forward from the fit of {old_model.get('fitted')}"
            model_groups.append(g)
    model = {
        "fitted": dt.date.today().isoformat(),
        "transfers": transfers,
        "units": "physical core-hours per predicted point-step (sizing.py)",
        "central": "geometric mean", "cautious": "90th percentile (the costly side)",
        "groups": model_groups, "overheads": model_overheads,
        "queue": queue_model(url, tok),
    }
    args.out_dir.mkdir(parents=True, exist_ok=True)
    (args.out_dir / "model.json").write_text(json.dumps(model, indent=1) + "\n")
    with (args.out_dir / "calibration_runs.csv").open("w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(runs[0]))
        w.writeheader()
        w.writerows(runs)
    for g in model_groups:
        print(f"{g['solver']:6s} {g['machine']:12s} {g['frequency']:6s} topo={g['topography']!s:5s} n={g['n']:4d} "
              f"mu={g['central']:.3e} cautious={g['cautious']:.3e} log_sd={g['log_sd'] or 0:.3f} "
              f"jobs {g['first_job']}..{g['last_job']}")
    for o in model_overheads:
        print(f"{o['solver']:6s} {o['machine']:12s} retry {o['retry_overhead']} other {o['other_tasks']}")
    for machine, q in model["queue"].items():
        wq = q["wait_quantiles_h"]
        print(f"queue {machine:12s} {len(q['campaigns'])} campaigns {q['first']}..{q['last']}, waits n={q['n_waits']} "
              f"p50 {wq[10] if wq else None} h p90 {wq[18] if wq else None} h, peak nodes {sorted(q['peak_nodes'])}; "
              + ", ".join(f"{b} nodes n={v['n']} p50 {v['quantiles_h'][10]} p90 {v['quantiles_h'][18]}"
                          for b, v in q["wait_quantiles_by_nodes"].items()))


if __name__ == "__main__":
    main()
