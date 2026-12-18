#!/usr/bin/env python3
"""Summarise what a flow.cylc runs, for costing: its machine, LF solver tasks and job shapes.

    flow_shape.py FLOW_DIR [--set 'SET="events"' ...] [--json]

Runs `cylc config FLOW_DIR` (Jinja2 expanded, inheritance resolved, task
parameters expanded); --set is passed through for flows that need template
variables (the error says which). Without cylc, or if it fails, it falls back to
reading flow.cylc's raw text, and says so: then read the file yourself too.

Reports:
- the platforms tasks run on (the machine), and the scheduling: cycling mode,
  cycle points, task parameters, queues (they bound concurrency, not cost);
- the LF tasks: those named sw4* / emod3d* or whose script runs sw4 or emod3d,
  with each one's platform, execution time limit and directives as cores
  (Slurm ntasks x cpus-per-task, PBS select chunks x ncpus) and nodes;
  `broadcast` when another task sets its shape at run time (cylc broadcast -n
  TASK), as the size_sw4 tasks do;
- how many LF jobs a cycle (or a parameter value) runs: alternative tasks
  (estimate:small? => emod3d_small | ...) run one of them, parallel variants
  (sw4<topography> with topography = topo, notopo) run each.

It does not decide the cost: estimate.py takes --lf-runs-per-realisation and
--topography from what this reports.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

LF_NAME = re.compile(r"^(sw4|emod3d)", re.I)
LF_SCRIPT = re.compile(r"(?<![\w-])(sw4|emod3d[\w.-]*)(?![\w-])\s+[^\n]*\b(input\.in|e3d\.par|par=)", re.I)
#: Machines whose scheduler counts SMT threads as cores (references/clusters.md).
SMT_PLATFORMS = {"cascade": 2}
MACHINES = {
    "cascade": "cascade", "mahuika": "mahuika", "nesi": "mahuika", "reannz": "mahuika", "rch": "rch",
    "marenostrum5": "marenostrum5", "mn5": "marenostrum5", "localhost": "localhost",
}


def parse(text: str) -> dict:
    """cylc config's output (INI-like, [[..]] nesting by bracket depth) into nested dicts."""
    root: dict = {}
    stack: list[dict] = [root]
    key = None
    lines = text.splitlines()
    i = 0
    while i < len(lines):
        line = lines[i]
        stripped = line.strip()
        i += 1
        if not stripped or stripped.startswith("#"):
            continue
        m = re.match(r"^(\[+)(.+?)(\]+)$", stripped)
        if m:
            depth = len(m[1])
            stack = stack[:depth]
            node = stack[-1].setdefault(m[2].strip(), {})
            stack.append(node)
            continue
        if "=" in stripped:
            key, value = (s.strip() for s in stripped.split("=", 1))
            if value.startswith('"""'):
                body = [value[3:]]
                while not body[-1].rstrip().endswith('"""') and i < len(lines):
                    body.append(lines[i])
                    i += 1
                value = "\n".join(body).rstrip().removesuffix('"""')
            stack[-1][key] = value
    return root


def cores_of(directives: dict) -> dict:
    """Cores (as the scheduler counts them) and nodes from Slurm or PBS directives."""
    d = {k.strip(): str(v).strip() for k, v in directives.items()}
    out: dict = {}
    if any(k.startswith("--") for k in d):
        ntasks = int(d.get("--ntasks", d.get("-n", "1")).split("-")[0] or 1)
        cpt = int(d.get("--cpus-per-task", "1") or 1)
        out["cores"] = ntasks * cpt if ("--ntasks" in d or "--cpus-per-task" in d) else None
        out["nodes"] = d.get("--nodes")
        out["hint"] = d.get("--hint")
        out["runner"] = "slurm"
    select = d.get("-l select")
    if select:
        total = 0
        for chunk in select.split("+"):
            parts = chunk.split(":")
            n = int(parts[0]) if parts[0].isdigit() else 1
            kv = dict(p.split("=", 1) for p in parts if "=" in p)
            total += n * int(kv.get("ncpus", 1))
            out["mpiprocs_per_chunk"] = kv.get("mpiprocs")
            out["nodes"] = (out.get("nodes") or 0) + n if isinstance(out.get("nodes"), int) or out.get("nodes") is None else out["nodes"]
        out["cores"] = total
        out["runner"] = "pbs"
        # PBS ncpus counts SMT threads where the site enables it (Cascade: ncpus=384 a node for 192
        # cores). mpiprocs x ompthreads is what the job uses; estimate.py's --cores wants physical.
        out["walltime"] = d.get("-l walltime")
    return out


def summarise(cfg: dict) -> dict:
    runtime = cfg.get("runtime", {})
    scheduling = cfg.get("scheduling", {})
    graph = "\n".join(v for v in scheduling.get("graph", {}).values() if isinstance(v, str))
    scripts = "\n".join(str(ns.get("script", "")) + str(ns.get("pre-script", "")) for ns in runtime.values())
    broadcast = set(re.findall(r"cylc broadcast[^\n]*?-n\s+([\w<>]+)", scripts))
    platforms: dict[str, int] = {}
    lf = []
    for name, ns in runtime.items():
        if name == "root" or name.isupper():
            continue  # families are written in capitals by convention; root holds defaults
        platform = ns.get("platform", runtime.get("root", {}).get("platform", ""))
        platforms[platform] = platforms.get(platform, 0) + 1
        script = str(ns.get("script", ""))
        if LF_NAME.match(name) or LF_SCRIPT.search(script):
            solver = "emod3d" if "emod3d" in (name + script).lower() else "sw4"
            lf.append({
                "task": name, "solver": solver, "platform": platform,
                "machine": MACHINES.get(platform.lower(), platform),
                "execution_time_limit": ns.get("execution time limit"),
                "shape_set_at_runtime": any(name == b or name.startswith(b.split("<")[0]) for b in broadcast),
                **cores_of(ns.get("directives", {})),
            })
            shape = lf[-1]
            smt = SMT_PLATFORMS.get(shape["machine"])
            shape["physical_cores"] = (shape["cores"] // smt) if (shape.get("cores") and smt) else shape.get("cores")
    # LF tasks the graph names, as written (with <param>), and whether they are alternatives.
    graph_lf = sorted(set(re.findall(r"\b((?:sw4|emod3d)\w*(?:<[^>]*>)?)", graph)))
    alternatives = bool(re.search(r"(?:sw4|emod3d)\w*(?:<[^>]*>)?\s*\|\s*(?:sw4|emod3d)", graph))
    return {
        "platforms": platforms,
        "machines": sorted({MACHINES.get(p.lower(), p) for p in platforms if p and p != "localhost"}),
        "cycling_mode": scheduling.get("cycling mode"),
        "initial_cycle_point": scheduling.get("initial cycle point"),
        "final_cycle_point": scheduling.get("final cycle point"),
        "task_parameters": cfg.get("task parameters", {}),
        "graph_lf_tasks": graph_lf,
        "lf_alternatives": alternatives,
        "lf_tasks": lf,
        "queues": {k: v.get("limit") for k, v in scheduling.get("queues", {}).items() if isinstance(v, dict)},
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("flow_dir", type=Path)
    parser.add_argument("--set", action="append", default=[], help="Jinja2 variable, as cylc's --set")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    flow_dir = args.flow_dir if args.flow_dir.is_dir() else args.flow_dir.parent
    method = "cylc config"
    text = ""
    if shutil.which("cylc"):
        cmd = ["cylc", "config", str(flow_dir)] + [f"--set={s}" for s in args.set]
        # cylc imports the flow's own lib/python: don't leave __pycache__ in the user's directory.
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=300,
                                env=os.environ | {"PYTHONDONTWRITEBYTECODE": "1"})
        if result.returncode == 0:
            text = result.stdout
        else:
            print(f"cylc config failed: {result.stderr.strip().splitlines()[-1] if result.stderr.strip() else '?'}"
                  " -- pass the variables it needs with --set; falling back to the raw file", file=sys.stderr)
    if not text:
        method = "raw flow.cylc (Jinja2 not expanded: read the file too)"
        text = re.sub(r"\{[{%#].*?[%}#]\}", "", (flow_dir / "flow.cylc").read_text(), flags=re.S)
    summary = {"flow": str(flow_dir), "method": method, **summarise(parse(text))}
    if args.json:
        print(json.dumps(summary, indent=1))
        return
    print(f"{summary['flow']} ({method})")
    print(f"  machines: {', '.join(summary['machines']) or '?'}  (platform task counts: {summary['platforms']})")
    print(f"  cycling: {summary['cycling_mode'] or 'datetime/none'} {summary['initial_cycle_point']}..{summary['final_cycle_point']}")
    if summary["task_parameters"]:
        for k, v in summary["task_parameters"].items():
            values = [x.strip() for x in str(v).split(",")]
            print(f"  parameter {k}: {len(values)} values ({', '.join(values[:6])}{', ...' if len(values) > 6 else ''})")
    print(f"  LF tasks in the graph: {', '.join(summary['graph_lf_tasks']) or 'none found'}"
          + ("  (alternatives: one runs per realisation)" if summary["lf_alternatives"] else ""))
    seen = set()
    for t in summary["lf_tasks"]:
        shape = (t["solver"], t["machine"], t.get("cores"), t.get("nodes"), t["execution_time_limit"], t["shape_set_at_runtime"])
        if shape in seen:
            continue
        seen.add(shape)
        n = sum(1 for u in summary["lf_tasks"] if (u["solver"], u["machine"], u.get("cores"), u.get("nodes"),
                                                    u["execution_time_limit"], u["shape_set_at_runtime"]) == shape)
        print(f"  {t['task']}{f' (+{n - 1} alike)' if n > 1 else ''}: {t['solver']} on {t['machine']}, "
              f"cores {t.get('cores')} (physical {t.get('physical_cores')}: pass this to estimate.py --cores) nodes {t.get('nodes')} limit {t['execution_time_limit'] or t.get('walltime')}"
              + ("  [shape broadcast at run time]" if t["shape_set_at_runtime"] else ""))
    if summary["queues"]:
        print(f"  queues: {summary['queues']}")


if __name__ == "__main__":
    main()
