# Starting a campaign

## Settle these first

Ask what the request leaves open. Each has bitten a real campaign.

1. **Have they run a simulation before?** If not, do
   `first-time-on-a-cluster.md` with them, the Cylc monitor included, and
   tell them to ask Jake Faulkner for the monitor token. Do this before
   designing anything.
2. **Purpose.** `validation` (recorded events, realisations from GeoNet CMT
   solutions, residual slices of each event's IMs against recordings and
   GMMs) or `forward` (NSHM ruptures or scenarios, no slices).
3. **Which events, exactly.** A list of ids. For validation: not every
   GeoNet event has a CMT solution (small ones often don't), and
   `realisation-gen gcmt` refuses those. For forward: an NSHM rupture id
   means a different rupture in each build of the database, and the pinned
   `nshmdb` reads only the schema it was released with. Get the database
   file, confirm each id resolves to the fault the person expects, and
   record the file's SHA-256 in the README.
4. **Tectonic type and nodal plane** (validation). The recipe defaults to
   `crustal` and the classifier's most likely plane. Subduction events need
   `interface` or `slab`, which changes the scaling relation, the GMMs and
   the source defaults; `classified` takes the classifier's opinion. If the
   person has hand-picked planes, that is a change to the recipe.
5. **Sites.** The default cluster, and for each cluster the project charged
   and the user whose scratch holds the shared stores (containers, NZCVM
   releases, SW4 builds). The template asks for Cascade's user even for a
   Mahuika-only campaign; give the same user.
6. **Where results go.** An rclone destination the person can write to.
7. **Budget.** Roughly how many core-hours they have. A handful of Mw 5.5-6.5
   events at 1 Hz with topography is tens of thousands.

## Generate it

Copier is non-interactive with `--defaults` and `-d`. `title` and
`cascade_user` have no defaults.

```
uvx copier copy --defaults \
    -d title="Kaikoura aftershocks" -d name=kaikoura_aftershocks \
    -d purpose=validation -d site=nesi \
    -d cascade_user=<user> -d nesi_user=<user> \
    -d upload_url=dropbox:/QuakeCoRE/<where> \
    gh:ucgmsim/simulation_workflow_template ~/src/kaikoura_aftershocks
cd ~/src/kaikoura_aftershocks
git init -b main && just check && git add -A && git commit -m "Generate the campaign"
```

`just check` creates the uv environment and `uv.lock`; commit the lock. CI
triggers on `main`, hence `-b main`. A fresh copy passes: it ships
`example/`, a set of one small event (about 60 core-hours on Cascade).

No `just`? `uvx --from rust-just just ...` runs it without installing.

## Make a set

1. Name the set for what it holds (`aftershocks`, `wairarapa`), not `events`
   or `nshm`. It becomes the workflow name `<name>/<set>` and the upload
   path.
2. Write `<set>/list.txt`: one id a line, `#` comments. Commit it. It is the
   record of what was asked for.
3. `just realisations <set>` makes each realisation and then writes
   `<set>/events.txt`. For validation, add the tectonic type by making
   events singly: `just realisation <set> <event> interface`.
4. An event that fails is reported and left out; the others are still
   ordered. Leave it in `list.txt`, commented out with the reason, and tell
   the person: they may have a typo, or may want to supply a mechanism.
5. Realisations from elsewhere (a source inversion, a hand-built scenario):
   see `cookbook.md`. Put each at `<set>/<event>/realisation.json` and run
   `just events <set>`.
6. Describe the set under "Sets" in the README: what the events are, how
   and when their realisations were made, what was left out.

Once a set has started running, only append to `events.txt`: cycle N is
line N, and reordering remaps every cycle. `just events` keeps existing
lines in place.

## Cost it

`just install` and `just check` both need `<set>/sw4_<site>.txt` for every
site the checks cover (Cascade and Mahuika as shipped), one line per event
in `events.txt`'s order:

    <event> <nodes> <memory> <hours>

- Cascade: whole nodes; memory is GB a node (at most 700); hours whole.
- Mahuika: `nodes` is nodes' worth of ranks (41 ranks of 4 cores each);
  memory is MB a CPU; hours whole.

Use the cost-realisations skill if it is available. It gives a plan with
nodes, GB a node and fractional hours per event; convert with

- Cascade: `<event> <nodes> <GB a node, rounded up> <hours, rounded up>`
- Mahuika: `<event> <nodes> <GB a node x 1024 / 164, rounded up> <hours, rounded up>`

Without that skill, don't guess shapes for real events. Ask the person for
measured runs of similar events (each run's `record_sw4` log holds the
scheduler's accounting), or for someone who can cost the set. Tell them the
total before anything is installed, and for which site it was fitted.

### Large events

Always double-check the resources of large events (about Mw 7.5 and up)
before installing, especially memory and wall clock time. Shapes and limits
that suit moderate crustal events have failed on them.

- **SW4 memory.** Every rank holds the whole rupture file twice while it
  loads the sources, and the plan's memory counts grid points only. Per
  node, allow

      440 B x grid points / nodes + 2 x ranks a node x size of srf.h5

  The second term is per node, so more nodes don't reduce it; ask for more
  memory a node. Before `srf.h5` exists, allow 1.1-3.3 KB a subfault (100
  subfaults a km2 at 0.1 km spacing). On Cascade SW4 has whole nodes, so a
  generous request (600 GB of a node's 739) costs nothing, as long as the
  user's total memory limit still allows the nodes wanted at once.
- **SW4 wall clock time.** Compare the limit with the cautious wall time of
  that event, not with the set's typical one.
- **The other tasks.** Their memory and time limits are fixed in
  `site/<site>.cylc` and `flow.cylc`, not costed per event. Check
  `rupture_to_srf`, `srf_to_hdf5`, `generate_stoch` and `hf_sim` against
  the largest rupture in the set ("Out of memory" in `runbook.md`). If
  `hf_sim` runs out of time, give it more cores before a longer limit.
- **Run one of the largest events early**, and compare its measured memory
  and time with the request before the other large ones start.

## Before install

`just check`, commit, then on the login node `just check-site <set>` and
`just install example` before the real set if the site or the pins are new
to this person. Then `just install <set>`.
