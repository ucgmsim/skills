# First time on a cluster

The goal is `just check-site example` printing `site ready`, then one small
event (`just install example`) running end to end, before a real set.
`check-site` reads the flow and reports everything missing at once; work
down its list rather than this page.

Things this page cannot tell you, to ask the person or their group: how
their account, two-factor login and project membership are set up, and
whether they may write to another user's scratch. An agent works through a
session the person opened and is watching; it never logs in itself.

## On the login node

1. **Tools.** `cylc` 8.7 or later, `git`, `rclone`, `apptainer`, `wget`,
   `curl`, `unzip`, `python3`, `just`, `uv`. Install the user-level ones with
   uv, never system-wide: `uv tool install cylc-flow==8.7.0 --with
   cylc-monitor` (this also installs the monitor plugin), `uv tool install
   rust-just`. If `uv` is missing, ask how the cluster expects it installed.
2. **The platform.** Copy the cluster's block from the campaign's
   `etc/global.cylc.example` into `~/.cylc/flow/global.cylc`. The scheduler
   runs on the login node and submits to the batch system.
3. **rclone.** A remote that can write the campaign's `upload_url` and read
   the site table (`SITES_URL` in `flow.cylc`). `rclone config` is
   interactive and opens a browser login: the person does it, not an agent.
   `rclone lsd <remote>:` should list their folders.
4. **The monitor.** Campaigns report to https://cylc.lispandfound.xyz
   (dashboard at `/-/dashboards/cylc`). The person must **ask Jake Faulkner
   for a writer token**; say this to them explicitly, it is not optional
   housekeeping. Then:

   ```
   mkdir -p ~/.config/cylc-monitor
   echo https://cylc.lispandfound.xyz > ~/.config/cylc-monitor/url
   install -m 600 /dev/stdin ~/.config/cylc-monitor/token   # paste, Ctrl-D
   ```

   and in `~/.cylc/flow/global.cylc`:

   ```
   [scheduler]
       [[main loop]]
           plugins = cylc monitor
   ```

   A scheduler loads the plugin only when it starts, so this comes before
   `just install`. The token is a secret: the person pastes it; never print
   it, put it on a command line, or commit it. `cylc-monitor-status --url
   https://cylc.lispandfound.xyz` prints what the dashboard shows. Turning
   on the platform's profiler (`[[[profiler]]] activate = True`) makes the
   monitor show what jobs used, not only what they asked for.
5. **Stores.** `site/<site>.cylc` names three directories under
   `<project scratch>/<user>/`: `containers`, `nzcvm_releases`, `sw4-build`.
   They are shared between workflows so each container, data release and
   SW4 build is fetched or built once. `check-site` creates them if it can.
   If the campaign was generated with someone else's user, the person needs
   write access there, or their own user in the site file.

## Cascade (ESNZ, PBS)

- Compute nodes have no internet. Downloads, uploads and the SW4 build run
  on the login node; the flow limits uploads to one at a time for that
  reason.
- `apptainer`, MPI and the compilers come from a spack environment named in
  the site file's `init-script` (`.../scratch/<user>/spack`, environment
  `sw4`). A new user either uses an existing one they can read or builds
  their own; ask which. `check-site` runs those lines and looks for
  `apptainer` and MPI.
- Jobs need the project (`-P`); without it PBS files them under the user.
- Nodes have 192 physical cores and 700 GB. PBS's `ncpus` counts both SMT
  threads, so `ncpus=8` is 4 physical cores.
- The SW4 binary needs `LD_PRELOAD=/lib64/libgcc_s.so.1` there (the login
  node's glibc is newer than the compute nodes'); the site file sets it.
  Without it every SW4 job dies in its first seconds.

## Mahuika (REANNZ, Slurm)

- Compute nodes have internet, so network tasks are small jobs.
- Compilers and MPI are modules, loaded in the site file.
- Jobs name `--account` and `--partition genoa`. Genoa nodes give jobs 164
  cores and about 320 GB; SW4 asks for ranks and memory per CPU, not whole
  nodes, because ranks fit into gaps within hours where whole nodes wait a
  day.
- `/nesi/nobackup` deletes files untouched for 90 days (`nn_doomed_list`
  shows candidates); check space with `storage_quota`. A paused campaign
  can lose its share directory.
- REANNZ's rules for AI agents are binding: scope every query to the user
  (`squeue --me`), poll slowly, no debug QoS in workflows, no unsupervised
  sessions.
- REANNZ planned a platform migration for 7-14 January 2027. After it,
  recheck the modules in the site file and re-cost sets fitted before it.

## The first run

`just install example` fetches the container (about 1.7 GB) and the NZCVM
release (about 1.2 GB), and builds SW4 with spack: about an hour the first
time, minutes afterwards. Then one event takes about 60 core-hours. Watch it
on the monitor or with `cylc tui <name>/example`. When it finishes, `just
results example <event>` downloads what was uploaded, `manifest.json`
included.

## A cluster the template doesn't have

Copy the nearer site file to `site/<name>.cylc`, add its platform to
`etc/global.cylc.example` and its name to `SITES` in `etc/check_flow.sh` and
`tests/test_flow.py`. It must give every batch task resources and define
`sw4_launch`, `sw4_broadcast`, `sw4_job_queued` and `sw4_accounting`. Get
node sizes, queue limits, where internet is reachable and where shared
stores may live from the person or the cluster's documentation; don't
invent them. Every set then needs a `sw4_<name>.txt`.
