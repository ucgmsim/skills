#!/usr/bin/env python3
"""Record (or replace) a transferred cost fit for a machine without calibration runs.

    record_transfer.py --machine milan --solver sw4 --from-machine mahuika \
        --factor 1.63 --log-sd 0.3 --basis "STREAM/core genoa 4.4 vs milan 2.7 GB/s"

Writes into references/model.json's `transfers`, dated today; calibrate.py keeps
transfers when it refits. estimate.py then costs --machine milan as
mu[from_machine] x factor, its cautious widened by log-sd (see references/new-cluster.md).
Also add the machine to references/clusters.md.
"""

import argparse
import datetime as dt
import json
from pathlib import Path

MODEL = Path(__file__).resolve().parent.parent / "references" / "model.json"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--machine", required=True)
    parser.add_argument("--solver", choices=["sw4", "emod3d"], required=True)
    parser.add_argument("--from-machine", required=True)
    parser.add_argument("--factor", type=float, required=True, help="mu_new / mu_from")
    parser.add_argument("--log-sd", type=float, default=0.3)
    parser.add_argument("--basis", required=True, help="what the factor rests on, with sources' dates")
    parser.add_argument("--model", type=Path, default=MODEL)
    args = parser.parse_args()
    model = json.loads(args.model.read_text())
    if not any(g["machine"] == args.from_machine and g["solver"] == args.solver for g in model["groups"]):
        raise SystemExit(f"{args.from_machine} has no {args.solver} fit to transfer from")
    transfers = [t for t in model.get("transfers", []) if (t["machine"], t["solver"]) != (args.machine, args.solver)]
    transfers.append({"machine": args.machine, "solver": args.solver, "from_machine": args.from_machine,
                      "factor": args.factor, "log_sd": args.log_sd, "basis": args.basis,
                      "date": dt.date.today().isoformat()})
    model["transfers"] = transfers
    args.model.write_text(json.dumps(model, indent=1) + "\n")
    print(f"recorded: {args.solver} on {args.machine} = {args.from_machine} x {args.factor} (log-sd {args.log_sd})")


if __name__ == "__main__":
    main()
