#!/usr/bin/env python3
"""Read-only SQL against the cylc-monitor Datasette (https://cylc.lispandfound.xyz).

    monitor.py --token-file PATH sql "select ... from jobs ..."     # CSV to stdout
    monitor.py --token-file PATH workflows                           # one line per workflow
    monitor.py --token-file PATH tasks WORKFLOW                      # core-hours by task family

The monitor needs a read token (the `cylc-reader` actor). This script never
looks for one on its own: pass --token-file, or set CYLC_MONITOR_READER_TOKEN_FILE.
Without either it exits with status 2 and says so; ask the user which token file
to use (theirs is conventionally ~/.config/cylc-monitor/reader-token). The token
is read from the file and sent only as a Bearer header; never print it.

The URL: --url, else $CYLC_MONITOR_URL, else ~/.config/cylc-monitor/url, else
https://cylc.lispandfound.xyz.

Core-hours here are what the monitor computes, cores x hours running, where cores
is what the job script asked for. On Cascade (PBS) that counts both SMT threads of
each core, twice the physical cores: `tasks` reports physical core-hours, halving
Cascade's (see references/clusters.md). Standard library only.
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import re
import sys
import urllib.parse
import urllib.request
from pathlib import Path

DEFAULT_URL = "https://cylc.lispandfound.xyz"
#: Platforms whose `cores` count SMT threads (physical = cores x factor).
PHYSICAL_PER_LISTED_CORE = {"cascade": 0.5}
PAGE = 1000


def token(args: argparse.Namespace) -> str:
    path = args.token_file or os.environ.get("CYLC_MONITOR_READER_TOKEN_FILE")
    if not path:
        print(
            "monitor.py: no read token given. Ask the user for the cylc-monitor read-token file "
            "(conventionally ~/.config/cylc-monitor/reader-token), then pass it with --token-file "
            "or set CYLC_MONITOR_READER_TOKEN_FILE.",
            file=sys.stderr,
        )
        sys.exit(2)
    p = Path(path).expanduser()
    if not p.is_file():
        print(f"monitor.py: token file {p} does not exist; ask the user for the right path.", file=sys.stderr)
        sys.exit(2)
    return p.read_text().strip()


def base_url(args: argparse.Namespace) -> str:
    if args.url:
        return args.url.rstrip("/")
    if os.environ.get("CYLC_MONITOR_URL"):
        return os.environ["CYLC_MONITOR_URL"].rstrip("/")
    f = Path("~/.config/cylc-monitor/url").expanduser()
    return (f.read_text().strip() if f.is_file() else DEFAULT_URL).rstrip("/")


def query(url: str, tok: str, sql: str) -> list[dict]:
    """One SQL query, every row: pages through Datasette's row limit with LIMIT/OFFSET."""
    rows: list[dict] = []
    paged = not re.search(r"\blimit\b", sql, re.I)
    offset = 0
    while True:
        text = f"select * from ({sql}) limit {PAGE} offset {offset}" if paged else sql
        req = urllib.request.Request(
            f"{url}/cylc.json?" + urllib.parse.urlencode({"sql": text, "_shape": "array"}),
            headers={"Authorization": f"Bearer {tok}"},
        )
        try:
            with urllib.request.urlopen(req, timeout=120) as response:
                batch = json.load(response)
        except urllib.error.HTTPError as e:
            if e.code in (401, 403):
                print("monitor.py: the monitor refused the token (HTTP %d); ask the user for a valid read token." % e.code,
                      file=sys.stderr)
                sys.exit(2)
            raise
        rows += batch
        if not paged or len(batch) < PAGE:
            return rows
        offset += PAGE


def family(name: str) -> str:
    """A task's family: its name without event/realisation suffixes and cylc parameters.

    emod3d_medium_2012p001403 -> emod3d_medium; hf_sim_Cook_Strait_2013p543824_R3 -> hf_sim;
    sw4_topo -> sw4_topo."""
    name = re.sub(r"_R\d+$", "", name)
    name = re.sub(r"_(?:[A-Za-z]+_)*(?:\d{4}p\d{6}|\d{6,})$", "", name)
    return name


def physical(row: dict) -> float:
    return PHYSICAL_PER_LISTED_CORE.get((row.get("platform") or "").lower(), 1.0)


def write_csv(rows: list[dict]) -> None:
    if not rows:
        return
    w = csv.DictWriter(sys.stdout, fieldnames=list(rows[0]))
    w.writeheader()
    w.writerows(rows)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--token-file")
    parser.add_argument("--url")
    sub = parser.add_subparsers(dest="command", required=True)
    s = sub.add_parser("sql")
    s.add_argument("sql")
    sub.add_parser("workflows")
    t = sub.add_parser("tasks")
    t.add_argument("workflow")
    args = parser.parse_args()
    tok, url = token(args), base_url(args)

    if args.command == "sql":
        write_csv(query(url, tok, args.sql))
    elif args.command == "workflows":
        write_csv(query(url, tok, "select workflow, health, uploaded_at, succeeded, failed, core_hours from workflows "
                                  "order by uploaded_at desc"))
    else:
        jobs = query(url, tok, "select name, platform, state, cores, run_s, time_limit_min from jobs where workflow = "
                     + "'" + args.workflow.replace("'", "''") + "'")
        out: dict[str, dict] = {}
        for j in jobs:
            f = out.setdefault(family(j["name"]), {"family": family(j["name"]), "platform": j["platform"], "jobs": 0,
                                                   "succeeded": 0, "physical_core_hours": 0.0, "failed_core_hours": 0.0})
            ch = (j["cores"] or 0) * physical(j) * (j["run_s"] or 0) / 3600
            f["jobs"] += 1
            f["physical_core_hours"] += ch
            if j["state"] == "succeeded":
                f["succeeded"] += 1
            elif j["state"] in ("failed", "submit-failed"):
                f["failed_core_hours"] += ch
        rows = sorted(out.values(), key=lambda r: -r["physical_core_hours"])
        total = sum(r["physical_core_hours"] for r in rows) or 1.0
        for r in rows:
            r["share"] = round(r["physical_core_hours"] / total, 4)
            r["physical_core_hours"] = round(r["physical_core_hours"], 1)
            r["failed_core_hours"] = round(r["failed_core_hours"], 1)
        write_csv(rows)


if __name__ == "__main__":
    main()
