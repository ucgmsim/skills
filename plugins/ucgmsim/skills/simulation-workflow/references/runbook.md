# Runbook: a campaign that is running

Each entry is what you see, why, and what to do. They come from real
campaigns. Numbers are from 1 Hz and 0.5 Hz SW4 runs with topography on
Cascade and Mahuika in 2026; treat them as orders of magnitude.

## Contents

- Looking at a run
- The safe moves
- SW4 failed or timed out
- Out of memory
- An event is stuck, or nothing new starts
- Jobs sit in the queue
- Upload and cleanup
- Fetching and building
- Changing a running campaign
- Half-written files

## Looking at a run

- The monitor: https://cylc.lispandfound.xyz, dashboard
  `/-/dashboards/cylc`, or `cylc-monitor-status --url
  https://cylc.lispandfound.xyz`.
- `cylc tui <name>/<set>` on the login node.
- A task's logs: `~/cylc-run/<name>/<set>/runN/log/job/<cycle>/<task>/NN/`
  with `job.out`, `job.err` and whatever the task wrote there (`sw4.log`,
  `nzcvm.log`, `sacct.txt` or `qstat.txt`, `rank_peaks.txt`). The cycle is
  the event's line number in `<set>/events.txt`.
- An event's files: `~/cylc-run/<name>/<set>/runN/share/<event>/`.

Read the job's own error before theorising. Keep scheduler queries scoped
to the user and slow.

## The safe moves

- **Rerun a task after fixing its cause:** `cylc trigger <workflow>//<cycle>/<task>`.
- **Give up on an event:** `cylc remove <workflow>//<cycle>/<task>` for its
  failed task. A stuck event stops counting against the events in flight, so
  the campaign carries on around it; removing it tidies the pool. Its
  working files stay in `share/<event>/` until deleted by hand, because
  `cleanup` never ran.
- **Change one job's resources:** `cylc broadcast <workflow> -p <cycle> -n
  <task> -s '[directives]<key>=<value>' -s 'execution time limit=PT<n>H'`,
  then trigger it. This is what `size_sw4` does for every event.
- **Pick up an edit to the flow:** commit, then `cylc vr <workflow>`
  (validate, reinstall, reload). The share directory survives a reinstall;
  anything else in the run directory that is not in the source is removed.
  Running jobs keep the script they started with.
- Ask before `cylc stop --kill`, `scancel`/`qdel` on running SW4 jobs, or
  deleting anything under `share/`: each discards paid-for work.

## SW4 failed or timed out

SW4 is never retried automatically: a retry costs its whole run again. A
person decides.

- **Died in its first seconds on Cascade, every event.** The login node's
  glibc is newer than the compute nodes'. The site file must launch SW4
  with `LD_PRELOAD=/lib64/libgcc_s.so.1`.
- **Hit its time limit.** Steep terrain shrinks SW4's time step (up to
  1.65x seen), so cost models fitted on gentler events under-predict; one
  1 Hz event timed out at 24 h. Check `sw4.log` for the time step and the
  step rate, re-cost with a margin, broadcast a longer limit and trigger.
  The run restarts from zero.
- **Ran far slower than its neighbours** (11 s a step against about 1).
  Ranks were sharing cores. On Slurm keep the site's `--cpu-bind=cores
  --distribution=block:block` launch; on PBS, whole nodes with exclusive
  placement.
- **Retriggered run has a strange movie.** Frames from the earlier attempt
  were still there. The task deletes `*.sw4img.h5` before launching; keep
  that line.
- **Refuses a realisation: "grid command sets a projection".** The
  realisation predates the workflow release in the container. See
  "Migrating realisations" in `cookbook.md`.

After any SW4 failure, read `record_sw4`'s log for that cycle: it holds the
scheduler's accounting and each rank's peak memory.

## Out of memory

The scheduler kills the job; `job.err` or the accounting in `record_sw4`'s
log (`sacct.txt`, `seff.txt` or `qstat.txt`) says so.

- **SW4 on Mahuika.** Memory is enforced per CPU per node, and a few ranks
  peak at several times the mean (6-10 GB against 2-3). Jobs killed at
  260 GB finished at 448 GB. Raise `--mem-per-cpu` by broadcast; fix the
  table for the remaining events.
- **SW4 on a large rupture.** `sw4.log` stops with no error, often just
  after `Bcast SRF-HDF5`, and `job.out` shows ranks killed by signal 9.
  `job.err` has the `cgroup/OOM` line only if the first node was the one
  that ran out. Every rank holds the whole rupture file twice: on Cascade
  (48 ranks a node) Mw 7.6-8.0 events with a 0.6-2.0 GB `srf.h5` were
  killed at 140-180 GB a node. Raise the memory a node, not the nodes; see
  "Large events" in `starting-a-campaign.md`. Fix the table, reinstall, and
  trigger `size_sw4` with `sw4`: `sw4` alone reuses the old broadcast.
- **Small tasks on big sources.** For an Mw 8 source, `rupture_to_srf`
  passed 4 GB, `srf_to_hdf5` and `generate_stoch` 8 GB, `hf_sim` 8 GB with
  many stations, and the velocity model 64 GB. Cylc's profiler under-reads
  these: the spike falls between samples. Raise the task's memory in every
  site file and say which event needed it in a comment.
- **`lf_to_xarray`.** It holds the whole low-frequency output in memory;
  26 GB was needed where 12 GB was killed. It is its own job for this
  reason; don't fold it back into SW4's.

## An event is stuck, or nothing new starts

- **The scheduler says it is stalled.** A failed task with nothing else to
  do. It waits for a person; trigger or remove the task.
- **No new events are starting.** Events in flight are at the limit
  (`EVENTS_IN_FLIGHT`). Each in-flight event holds its velocity model and
  SW4 output on scratch until `cleanup`. Look for events that finished SW4
  but are waiting on an upload, or a failed optional task.
- **A removed event's downstream tasks linger.** Remove them too, or they
  wait forever on an output that will never come.
- **Events started out of order.** Admission is by count, not by a window
  from the oldest cycle, so a slow event does not hold back later ones.
  That is intended.

## Jobs sit in the queue

- **PBS: "Can Never Run: Insufficient amount of resource".** The job asks
  for more than the queue has (for example 8 nodes in a 4-node high-memory
  queue). Fix the shape or the queue; `qmove` moves a queued job.
- **Slurm: large exact-node requests wait days.** A job needing exactly 10
  nodes sat two days; ranks spread over a range (`--nodes=N-10`) fit into
  gaps in hours. Shorter time limits backfill sooner.
- **Fewer SW4 jobs run than the limit allows.** The flow's `sw4` queue
  counts jobs still waiting in the batch system. See `tuning.md`.
- Check a shape without submitting: `sbatch --test-only`.

## Upload and cleanup

- **`cleanup` failed on a size mismatch.** Deliberate: it compares every
  uploaded file with the remote before deleting anything, and keeps
  everything if they differ. Trigger `upload` again, then `cleanup`.
- **`upload` failed.** It retries three times on its own, for a bad network
  minute. If it still fails, read the rclone error: check the remote still
  lists (`rclone lsd <remote>:`); if its login has lapsed the person
  re-authorises it (`rclone config reconnect <remote>:`), not an agent.
- **No `manifest.json` on the remote.** The upload did not finish; the
  manifest goes last.
- **`No space left on device` in a container task** (the shake movie). A
  container run with `-c` gets a small in-memory `/tmp`. Bind a scratch
  directory over `/tmp` for that task, as `shake_movie` does.
- **A failed shake movie does not block the event.** It is optional in the
  graph; the event uploads without it.

## Fetching and building

- **NZCVM checksum mismatch.** The release's assets were replaced while
  downloading; the retry gets the new ones.
- **A task never submits and Cylc reports a script error.** A quoting
  mistake in a task's script. `just check` shellchecks every job script as
  the scheduler would write it; run it before installing.
- **`build_sw4` refuses a build without `+zfp`.** Without it SW4 writes
  movie frames uncompressed, tens to hundreds of GB an event.
- **SW4's spack build fails on Cascade at fftw.** The MPI prefix is wrong
  for oneAPI; the site file sets `SW4_MPI_PREFIX`.
- **Building a container fails on chown.** Unprivileged apptainer builds
  don't work on network filesystems; build in `/dev/shm` (it counts against
  the job's memory) or on a workstation (`just build upload`).

## Changing a running campaign

- **Adding events.** Append their ids to `list.txt`, make their
  realisations, `just events` (existing lines keep their place), cost the
  new lines for every site, `just check`, commit. The running workflow's
  final cycle is fixed at install, so the new lines need the workflow's
  final cycle point extended after `cylc vr`. There is no tested recipe
  for this; say so, and if the campaign can wait, run the additions as a
  second set instead.
- **Moving a pin.** Not inside a set. Results before and after are not
  comparable, and the manifest will show two sets of pins under one name.
- **Editing a task.** Commit, `just check`, `cylc vr`. Cycles already past
  that task keep their old results; decide with the person whether they
  need rerunning.

## Half-written files

Every ucgmsim command that takes a realisation writes to it. Two tasks on
one `realisation.json` at once means one reads half a file and fails with a
JSON error. The graph runs them in a chain and gives the low-frequency
branch its own copy (`lf/realisation.json`). A new task that takes a
realisation goes in the chain or gets its own copy.
