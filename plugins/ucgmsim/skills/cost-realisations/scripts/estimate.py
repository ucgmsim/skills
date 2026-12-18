#!/usr/bin/env python3
"""Central and cautious core-hours for a batch of sized realisations.

    estimate.py sizes.csv --machine MACHINE [--solver sw4|emod3d]
        [--variants topo,notopo] [--lf-runs-per-realisation N]
        [--cores C --time-limit-hours H] [--out per_realisation.csv] [--json]

sizes.csv comes from size_realisations.py (its solver must match --solver).
MACHINE is a calibrated machine in references/model.json (cascade, mahuika, rch,
marenostrum5) or one with a recorded transfer (references/new-cluster.md).

Per realisation and LF run:
    central  = mu_central  x point_steps        (mu: geometric mean of the fit)
    cautious = mu_cautious x point_steps        (mu: its 90th percentile)
Batch:
    LF       = sum over realisations x variants x lf_runs_per_realisation
    total    = LF x (1 + other_tasks) x (1 + retry_overhead)
with other_tasks (HF, BB, IMs, velocity models, ...) and retry_overhead (failed
LF jobs re-run) at their central and cautious values for the solver and machine.
The cautious total takes every factor at its cautious value, the convention of
the earlier costings (darfield sw4_calibration.py): it is deliberately pessimistic.

Physical core-hours throughout. Cascade's PBS counts SMT threads, so what
Cascade's accounting (and the cylc monitor) shows is twice these.

When the model has no fit for (solver, machine, frequency, topography), the
estimate borrows: the same machine's other topography or frequency scaled by the
ratio measured on a machine that has both, or another machine's fit scaled by
the ratio of a group both share. A borrowed fit is flagged, and its cautious
value widened to the lognormal 90th percentile of the combined spread.
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import sizing  # noqa: E402

Z90 = 1.2816


def frequency_of(row: dict, solver: str) -> str:
    if solver == "emod3d":
        h = float(row.get("resolution_km") or 0.1)
        return f"{round(h * 1000)}m"
    version = row.get("defaults_version", "")
    return version.removeprefix("26.7.") if version.startswith("26.7.") else (version or "1Hz")


class Model:
    def __init__(self, path: Path):
        self.raw = json.loads(path.read_text())
        self.groups = {(g["solver"], g["machine"], g["frequency"], g["topography"]): g for g in self.raw["groups"]}
        self.transfers = {(t["machine"], t["solver"]): t for t in self.raw.get("transfers", [])}

    def machines(self) -> set[str]:
        return {k[1] for k in self.groups} | {k[0] for k in self.transfers}

    def pairs(self) -> list[str]:
        return sorted({f"{k[0]} on {k[1]}" for k in self.groups} | {f"{k[1]} on {k[0]} (transferred)" for k in self.transfers})

    def _sd(self, g: dict) -> float:
        if g.get("log_sd"):
            return g["log_sd"]
        return math.log(g["cautious"] / g["central"]) / Z90 if g["cautious"] > g["central"] else 0.25

    def mu(self, solver: str, machine: str, freq: str, topo: bool | None) -> dict:
        """{central, cautious, how, n, first_job, last_job, range} for the group, borrowing when it is missing."""
        topo = None if solver == "emod3d" else topo
        key = (solver, machine, freq, topo)
        if key in self.groups:
            g = self.groups[key]
            return {"central": g["central"], "cautious": g["cautious"], "how": "fitted", "n": g["n"],
                    "first_job": g["first_job"], "last_job": g["last_job"], "range": g["point_steps_range"]}
        if (machine, solver) in self.transfers:
            t = self.transfers[(machine, solver)]
            base = self.mu(solver, t["from_machine"], freq, topo)
            sd = math.sqrt((math.log(base["cautious"] / base["central"]) / Z90) ** 2 + t.get("log_sd", 0.3) ** 2)
            c = base["central"] * t["factor"]
            return {"central": c, "cautious": c * math.exp(Z90 * sd),
                    "how": f"transferred from {t['from_machine']} x {t['factor']:.3g} ({t['basis']}, {t['date']})",
                    "n": 0, "first_job": None, "last_job": None, "range": base["range"]}
        # Borrow: mu[machine, f, t] x mu[m2, freq, topo] / mu[m2, f, t], over every machine m2 that has
        # both groups and every group (f, t) this machine has; the least combined spread wins.
        best = None
        for (s, m, f, tp), g in self.groups.items():
            if s != solver or m != machine:
                continue
            for (s2, m2, f2, tp2), g2 in self.groups.items():
                g3 = self.groups.get((solver, m2, f, tp))
                if s2 != solver or m2 == machine or (f2, tp2) != (freq, topo) or g3 is None:
                    continue
                sds = [self._sd(g), self._sd(g2), self._sd(g3)]
                label = lambda f_, t_: f"{f_}{'/topo' if t_ else '/flat' if t_ is False else ''}"
                how = f"borrowed: {machine} {label(f, tp)} x {m2}'s {label(freq, topo)} / {label(f, tp)}"
                cand = (g["central"] * g2["central"] / g3["central"], sds, how, g)
                if best is None or sum(x * x for x in sds) < sum(x * x for x in best[1]):
                    best = cand
        if best is None:
            raise SystemExit(
                f"no fit for {solver} on {machine} at {freq} ({'topography' if topo else 'flat'}) and nothing to borrow "
                f"from. Calibrated: {', '.join(self.pairs())}. To cost it anyway, transfer a fit (references/new-cluster.md)."
            )
        central, sds, how, g = best
        return {"central": central, "cautious": central * math.exp(Z90 * math.sqrt(sum(x * x for x in sds))),
                "how": how, "n": 0, "first_job": g["first_job"], "last_job": g["last_job"],
                "range": g["point_steps_range"]}

    def overheads(self, solver: str, machine: str) -> dict:
        rows = [o for o in self.raw["overheads"] if o["solver"] == solver]
        exact = [o for o in rows if o["machine"] == machine]
        o = exact[0] if exact else None
        if o is None:
            anchor = next((t["from_machine"] for t in self.raw.get("transfers", [])
                           if t["machine"] == machine and t["solver"] == solver), None)
            if anchor and anchor != machine:
                got = self.overheads(solver, anchor)
                return got | {"how": f"no {machine} campaigns: {anchor}'s, which its fit is transferred from"}
            if not rows:
                return {"other": (0.02, 0.05), "retry": (0.05, 0.2), "how": "no campaigns: assumed"}
            # Pool the solver's other machines, taking the larger of each.
            return {
                "other": (max(r["other_tasks"]["central"] for r in rows), max(r["other_tasks"]["cautious"] for r in rows)),
                "retry": (max(r["retry_overhead"]["central"] for r in rows), max(r["retry_overhead"]["cautious"] for r in rows)),
                "how": f"no {machine} campaigns: the largest of {', '.join(r['machine'] for r in rows)}",
            }
        return {"other": (o["other_tasks"]["central"], o["other_tasks"]["cautious"]),
                "retry": (o["retry_overhead"]["central"], o["retry_overhead"]["cautious"]),
                "how": f"{o['n_workflows']} {machine} campaign(s)", "worst_retry": o["retry_overhead"]["worst"]}


MAG_BINS = [5.5, 6.0, 6.5, 7.0, 7.5, 8.0, 8.5, 10.0]


def breakdowns(per: list[dict]) -> dict[str, list[dict]]:
    """LF core-hours by tectonic type (when the realisations say) and by magnitude bin."""
    def summarise(key: str, label) -> list[dict]:
        groups: dict[str, list[dict]] = {}
        for p in per:
            g = label(p)
            if g is not None:
                groups.setdefault(g, []).append(p)
        out = []
        for g, ps in groups.items():
            c = sorted(p["central_core_hours"] for p in ps)
            out.append({"group": g, "order": (min(float(p["magnitude"]) for p in ps),) if key == "magnitude" else g, "n": len(ps), "central": sum(c), "cautious": sum(p["cautious_core_hours"] for p in ps),
                        "median": c[len(c) // 2], "largest": c[-1]})
        out.sort(key=lambda o: o["order"])
        for o in out:
            del o["order"]
        return out

    def mag_bin(p: dict) -> str | None:
        try:
            m = float(p["magnitude"])
        except (TypeError, ValueError):
            return None
        if m != m:
            return None
        lo = 0.0
        for hi in MAG_BINS:
            if m <= hi:
                return f"Mw {lo:.1f}-{hi:.1f}" if lo else f"Mw <= {hi:.1f}"
            lo = hi
        return f"Mw > {MAG_BINS[-1]}"

    out = {}
    if len({p.get("tect_type") for p in per if p.get("tect_type")}) > 1:
        out["tectonic type"] = summarise("tect_type", lambda p: p.get("tect_type") or None)
    mags = summarise("magnitude", mag_bin)
    if len(mags) > 1:
        out["magnitude"] = mags
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("sizes", type=Path)
    parser.add_argument("--machine", required=True)
    parser.add_argument("--solver", choices=["sw4", "emod3d"], default="sw4")
    parser.add_argument("--variants", help="SW4: comma-separated topo,notopo; default: the realisation's own")
    parser.add_argument("--lf-runs-per-realisation", type=int, default=1,
                        help="LF jobs each realisation runs per variant (e.g. two velocity models)")
    parser.add_argument("--cores", type=int, help="physical cores an LF job gets, for wall time")
    parser.add_argument("--time-limit-hours", type=float, help="the LF task's execution time limit")
    parser.add_argument("--model", type=Path, default=HERE.parent / "references" / "model.json")
    parser.add_argument("--out", type=Path, help="per-realisation CSV")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()

    model = Model(args.model)
    if args.machine not in model.machines():
        raise SystemExit(f"{args.machine!r} is not calibrated (have: {', '.join(model.pairs())}). "
                         "Follow references/new-cluster.md to transfer a costing to it.")
    rows = [r for r in csv.DictReader(args.sizes.open())]
    bad = [r for r in rows if r.get("error")]
    rows = [r for r in rows if not r.get("error")]
    if rows and rows[0].get("solver") and rows[0]["solver"] != args.solver:
        raise SystemExit(f"{args.sizes} was sized for {rows[0]['solver']}, not {args.solver}: rerun size_realisations.py")
    variants = [v.strip() for v in args.variants.split(",")] if args.variants else None

    per, used, out_of_range = [], {}, 0
    lf_c = lf_k = 0.0
    walls = []
    for r in rows:
        freq = frequency_of(r, args.solver)
        point_steps = float(r["point_steps"])
        runs = []
        if args.solver == "sw4":
            own = r.get("topography") in ("True", "true", "1")
            for v in variants or ["topo" if own else "notopo"]:
                topo = v == "topo"
                # sizes.csv steps are at the realisation's own topography; rescale dt for the other.
                scale = 1.0 if topo == own else (sizing.K_TOPO / sizing.K_FLAT if not topo else sizing.K_FLAT / sizing.K_TOPO)
                runs.append((v, topo, point_steps * scale))
        else:
            runs.append(("emod3d", None, point_steps))
        for v, topo, ps in runs:
            mu = model.mu(args.solver, args.machine, freq, topo)
            used[(freq, v)] = mu
            lo, hi = mu["range"]
            if not (lo / 2 <= ps <= hi * 2):
                out_of_range += 1
            c, k = mu["central"] * ps * args.lf_runs_per_realisation, mu["cautious"] * ps * args.lf_runs_per_realisation
            lf_c += c
            lf_k += k
            row = {"realisation": r.get("name") or r["realisation"], "magnitude": r.get("magnitude"), "tect_type": r.get("tect_type", ""), "variant": v,
                   "frequency": freq, "points": r.get("padded_points") or r.get("points"), "point_steps": f"{ps:.4g}", "central_core_hours": round(c, 1),
                   "cautious_core_hours": round(k, 1)}
            if args.cores:
                wc = mu["central"] * ps / args.cores
                wk = mu["cautious"] * ps / args.cores
                walls.append((wk, row["realisation"], v))
                row |= {"wall_hours_central": round(wc, 2), "wall_hours_cautious": round(wk, 2)}
            per.append(row)

    # Domains that have run before on this machine: their measured cost beats the fit.
    measured = []
    cal = args.model.parent / "calibration_runs.csv"
    if cal.exists():
        past = [c for c in csv.DictReader(cal.open()) if c["solver"] == args.solver and c["machine"] == args.machine]
        for p in per:
            ps = float(p["point_steps"])
            # Same size and same event: equal default domains (every small event's) are not the same run.
            name = p["realisation"].lower().replace(" ", "_")
            same = [float(c["core_hours"]) for c in past if abs(float(c["point_steps"]) / ps - 1) < 0.005
                    and c["event"] and (name in c["event"].lower() or c["event"].lower() in name)]
            if same:
                gm = math.exp(sum(map(math.log, same)) / len(same))
                measured.append({"realisation": p["realisation"], "variant": p["variant"], "runs": len(same),
                                 "measured_core_hours": round(gm, 1), "central_core_hours": p["central_core_hours"],
                                 "cautious_core_hours": p["cautious_core_hours"]})
    oh = model.overheads(args.solver, args.machine)
    breakdown = breakdowns(per)
    total_c = lf_c * (1 + oh["other"][0]) * (1 + oh["retry"][0])
    total_k = lf_k * (1 + oh["other"][1]) * (1 + oh["retry"][1])
    summary = {
        "solver": args.solver, "solver_was_default": "--solver" not in sys.argv, "machine": args.machine,
        "realisations": len(rows), "failed_to_size": len(bad), "lf_jobs": len(per) * args.lf_runs_per_realisation,
        "lf_central": lf_c, "lf_cautious": lf_k, "other_tasks": oh["other"], "retry_overhead": oh["retry"],
        "overheads_from": oh["how"], "total_central": total_c, "total_cautious": total_k,
        "fits": {f"{f}/{v}": {k: m[k] for k in ("central", "cautious", "how", "n", "first_job", "last_job")}
                 for (f, v), m in used.items()},
        "outside_calibrated_size": out_of_range, "model_fitted": model.raw["fitted"], "measured_before": measured, "breakdown": breakdown,
    }
    if args.cores and args.time_limit_hours:
        over = sorted((w for w in walls if w[0] > 0.9 * args.time_limit_hours), reverse=True)
        summary["over_time_limit"] = [{"realisation": n, "variant": v, "wall_hours_cautious": round(w, 2)} for w, n, v in over]
    if args.out:
        with args.out.open("w", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=list(dict.fromkeys(k for p in per for k in p)))
            w.writeheader()
            w.writerows(per)
    if args.json:
        print(json.dumps(summary, indent=1, default=str))
        return
    print(f"{summary['realisations']} realisations, {summary['lf_jobs']} {args.solver.upper()} LF jobs on {args.machine}"
          f"{' (solver: SW4, the default)' if summary['solver_was_default'] else ''}"
          + (f"; {len(bad)} could not be sized" if bad else ""))
    print(f"  LF          central {lf_c:12,.0f}   cautious {lf_k:12,.0f}  physical core-hours")
    print(f"  + other     x{1 + oh['other'][0]:.3f} / x{1 + oh['other'][1]:.3f}   + retries x{1 + oh['retry'][0]:.3f} / "
          f"x{1 + oh['retry'][1]:.3f}  ({oh['how']})")
    print(f"  TOTAL       central {total_c:12,.0f}   cautious {total_k:12,.0f}  physical core-hours")
    for key, m in summary["fits"].items():
        print(f"  fit {key}: mu {m['central']:.3e} / {m['cautious']:.3e}; {m['how']}"
              + (f", n={m['n']}, jobs {m['first_job']}..{m['last_job']}" if m["n"] else ""))
    if out_of_range:
        print(f"  {out_of_range} LF runs are over 2x outside the sizes the fit was calibrated on: extrapolated")
    top = sorted(per, key=lambda p: -p["cautious_core_hours"])[:5]
    share = sum(p["central_core_hours"] for p in top) / lf_c if lf_c else 0
    print(f"  largest 5 ({share:.0%} of LF): " + ", ".join(f"{p['realisation']} {p['central_core_hours']:,.0f}" for p in top))
    for key, groups in breakdown.items():
        print(f"  by {key}:")
        for g in groups:
            print(f"    {g['group']:22s} n={g['n']:4d}  LF central {g['central']:12,.0f}  cautious {g['cautious']:12,.0f}  "
                  f"median {g['median']:8,.0f}  largest {g['largest']:8,.0f}")
    if measured:
        above = [m for m in measured if m["measured_core_hours"] > m["cautious_core_hours"]]
        print(f"  {len(measured)} of these domains ran before on {args.machine}: measured / central = "
              f"{math.exp(sum(math.log(m['measured_core_hours'] / m['central_core_hours']) for m in measured) / len(measured)):.2f}"
              + (f"; {len(above)} measured above cautious (e.g. {above[0]['realisation']} {above[0]['measured_core_hours']:,.0f} "
                 f"vs {above[0]['cautious_core_hours']:,.0f}): budget those at their measured cost" if above else ""))
    if summary.get("over_time_limit"):
        print(f"  {len(summary['over_time_limit'])} LF jobs' cautious wall time exceeds 90% of the "
              f"{args.time_limit_hours} h limit on {args.cores} cores")


if __name__ == "__main__":
    main()
