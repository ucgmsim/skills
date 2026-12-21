# Tuning how much runs at once

Two settings at the top of `flow.cylc` pace a campaign.

## `SW4_JOBS`: SW4 jobs submitted at once

Set it at, or a little above, what the site's per-user limits will run at
the set's job shapes, so the batch system sets the pace.

- Too low leaves nodes idle. Cylc's queue counts jobs still *waiting* in
  the batch system, so on Mahuika a limit of 8 ran only about 5 at a time;
  raising it to 10 took 7-11% off a campaign. Past 12 the extra jobs only
  waited.
- Much too high just moves the wait from Cylc into the batch queue, where
  it is harder to change.

Limits seen in 2026 (ask the cluster for current ones):

- Cascade `shortq`: 15,360 `ncpus` (40 whole nodes) and about 29.6 TB a
  user. At 1-2 nodes a job, `SW4_JOBS = 40`.
- Cascade memory was the binding limit once: asking 700 GB a node let 2
  eight-node jobs run; asking 1,200 GB a job (150 GB a node, about 1.5x
  what was needed) let 12.
- Mahuika normal QoS: 2,688 cores (5,376 SMT CPUs) and 6 TB a user, 10
  nodes a job, 1,000 queued jobs. Three 820-core jobs fill it.

Shapes matter as much as the count:

- On Mahuika, half-node jobs (82 ranks) start hours before full-node ones
  (164) for the same core-hours, and short time limits backfill.
- A separate, shorter limit for a cheaper variant lets it fill gaps.
- Ask for the memory the job needs with a margin, not a node's worth: the
  per-user memory limit is shared across all the jobs.

## `EVENTS_IN_FLIGHT`: events admitted at once

Every admitted event holds its velocity model and SW4 output on scratch
until its `cleanup`. So this is a disk budget as well as a queue.

- About twice `SW4_JOBS` keeps SW4 fed while the rest of each event's
  pipeline runs (64 events for 40 SW4 jobs on Cascade).
- A 1 Hz velocity model is tens of GB an event. On a project scratch with
  little room, 24 waiting events parked terabytes for nothing; 6-12 was
  enough to keep 12 SW4 jobs fed.
- Check `storage_quota` (Mahuika) or the project's quota before raising it.

## Order

`events.txt` is the order events start in. Putting the largest first means
the long jobs are queued early and the small ones fill in at the end, and
that a bad job shape shows up on the first day. Decide the order before the
set starts; afterwards only append.

## Checking the guesses

`record_sw4` saves the scheduler's accounting for every SW4 job, finished or
killed, and the monitor collects them. After the first few events, compare
elapsed time and peak memory with the table and fix the remaining lines
before they run. A measured factor is worth more than a margin.
