#!/usr/bin/env python3
"""Size a batch of realisations: one CSV row each, the input to estimate.py.

    size_realisations.py REALISATIONS... --out sizes.csv [--solver sw4|emod3d]
        [--workflow-env ~/src/workflow] [--jobs 8] [--resolution-km 0.1]

REALISATIONS are realisation JSON files or directories (searched recursively for
*.json that hold a `metadata` section). A realisation without a `domain` section is
copied to a scratch directory and `generate-domain COPY --solver SOLVER` is run on
the copy, never the original (generate-domain rewrites its file in place).
generate-domain comes from ucgmsim/workflow: --workflow-env names a checkout with
a .venv (default ~/src/workflow); without one it runs through
`uv run --with ucgmsim-workflow`. About 3 s a realisation; --jobs runs them in parallel.

The domain differs by solver (SW4 domains keep sources out of the sponge), so the
sizes are for the solver asked for. Rows record which defaults filled gaps.
Python standard library only, besides generate-domain.
"""

from __future__ import annotations

import argparse
import concurrent.futures as cf
import csv
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import sizing  # noqa: E402


def find(paths: list[str]) -> list[Path]:
    out = []
    for p in map(Path, paths):
        candidates = sorted(p.rglob("*.json")) if p.is_dir() else [p]
        for f in candidates:
            try:
                with f.open() as fh:
                    head = json.load(fh)
            except (OSError, json.JSONDecodeError):
                continue
            if isinstance(head, dict) and "metadata" in head and "sources" in head:
                out.append(f)
    return out


def generate_domain_command(env: Path | None) -> list[str]:
    if env and (env / ".venv" / "bin" / "generate-domain").exists():
        return [str(env / ".venv" / "bin" / "generate-domain")]
    if shutil.which("generate-domain"):
        return ["generate-domain"]
    return ["uv", "run", "--with", "ucgmsim-workflow", "generate-domain"]


def size_one(path: Path, solver: str, command: list[str], scratch: Path, resolution_km: float | None) -> dict:
    realisation = json.loads(path.read_text())
    generated = False
    if not isinstance(realisation.get("domain", {}).get("domain"), list):
        copy = scratch / f"{abs(hash(str(path)))}_{path.name}"
        shutil.copy(path, copy)
        result = subprocess.run([*command, str(copy), "--solver", solver], capture_output=True, text=True)
        if result.returncode != 0:
            return {"realisation": str(path), "error": (result.stderr.strip().splitlines() or ["generate-domain failed"])[-1][:300]}
        realisation = json.loads(copy.read_text())
        generated = True
    row = {
        "realisation": str(path),
        "name": realisation.get("metadata", {}).get("name", path.stem),
        "defaults_version": realisation.get("metadata", {}).get("defaults_version", ""),
        "tect_type": realisation.get("empirical", {}).get("tect_type", ""),
        "magnitude": round(max(realisation.get("magnitudes", {}).get("magnitudes", {"": float("nan")}).values()), 3),
        "domain_generated": generated,
        "solver": solver,
    }
    try:
        row |= sizing.sw4_size(realisation) if solver == "sw4" else sizing.emod3d_size(realisation, resolution_km)
    except ValueError as e:
        row["error"] = str(e)
    return row


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("realisations", nargs="+")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--solver", choices=["sw4", "emod3d"], default="sw4")
    parser.add_argument("--workflow-env", type=Path, default=Path("~/src/workflow").expanduser())
    parser.add_argument("--jobs", type=int, default=min(8, os.cpu_count() or 1))
    parser.add_argument("--resolution-km", type=float, help="EMOD3D grid spacing, if not the realisation's")
    args = parser.parse_args()

    files = find(args.realisations)
    if not files:
        sys.exit("no realisation files found")
    command = generate_domain_command(args.workflow_env)
    rows = []
    with tempfile.TemporaryDirectory(prefix="cost-realisations-") as scratch:
        with cf.ThreadPoolExecutor(args.jobs) as pool:
            futures = [pool.submit(size_one, f, args.solver, command, Path(scratch), args.resolution_km) for f in files]
            for i, fut in enumerate(cf.as_completed(futures), 1):
                rows.append(fut.result())
                if i % 25 == 0 or i == len(files):
                    print(f"sized {i}/{len(files)}", file=sys.stderr)
    rows.sort(key=lambda r: r["realisation"])
    fields = list(dict.fromkeys(k for r in rows for k in r))
    with args.out.open("w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)
    errors = [r for r in rows if r.get("error")]
    print(f"{args.out}: {len(rows) - len(errors)} sized, {len(errors)} failed"
          + (f" (first: {errors[0]['realisation']}: {errors[0]['error']})" if errors else ""), file=sys.stderr)


if __name__ == "__main__":
    main()
