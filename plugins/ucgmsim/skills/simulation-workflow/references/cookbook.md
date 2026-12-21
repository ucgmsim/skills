# Cookbook: changing a campaign

Patterns taken from campaigns that ran. The code is adapted to the
template's names; after any of these, `just check`, and try
`just install example` on a site before a real set. Read the campaign's own
`CLAUDE.md` first.

## Contents

- Add a task
- Run each event more than once (variants)
- A trial of a few events
- Realisations that don't come from the recipe
- Migrating realisations to a new workflow release
- After the run: results, IMDBs, analysis
- A solver other than SW4
- Inside a paper repository
- Bringing an older repository into line

## Add a task

1. **Graph.** Put it after what it reads. Decide whether the event should
   wait for it:
   - a *result* someone will analyse is required: `im_calc => my_task` and
     add `my_task` to the `=> upload` join;
   - a *presentation or diagnostic* product (a movie, a quick-look plot)
     is optional, so its failure never holds back the science:
     `my_task:finish | my_task:submit-fail? => upload`, and leave its file
     out of `cleanup`'s check.
2. **The task.** A comment saying what it reads and writes, and an
   `execution time limit`. A script of the campaign's own goes in `bin/`
   (installed with the flow; `scripts/` is not) and runs as

   ```
   script = apptainer exec -c "$CONTAINER" python -I "$CYLC_WORKFLOW_RUN_DIR/bin/my_task.py" "$LF_DIR/intensity_measures.h5" "$LF_DIR/my_output.png"
   ```

   The run and share directories are already bound into the container.
   Check the container has what the script imports (`container/runner.def`,
   `ucgmsim-packages.txt`); a new package means a new container and a new
   pin.
3. **Resources in every site file.** Mahuika: `--cpus-per-task` and
   `--mem`. Cascade: `-l = select=1:ncpus=N:mem=Mgb`. There `ncpus` counts
   SMT threads (`ncpus=8` is 4 physical cores), and the shipped tasks are
   not consistent about doubling, so say which you chose. A test fails a
   batch task with no cores on any site.
4. **If it produces a file to keep:** add it to `upload`'s `--include`
   list, to `cleanup`'s `rclone check` list (unless optional), to `RESULTS`
   in `bin/write_manifest.py`, and to the `[meta]` description and README.
5. **Bookkeeping for a new `bin/*.py`:** add it to deptry's
   `known_first_party` and `[tool.npdlint] include` in `pyproject.toml`,
   and give it a test. `just check` runs the flow checks and pytest; CI
   also runs ruff, ty, deptry and npdlint.
6. **A stub** for a script not written yet should fail loudly
   (`raise NotImplementedError`), never write a placeholder that would be
   uploaded as a result. Say that events will stop at it until it is
   written, or make it optional meanwhile.
7. A task that needs the internet inherits `NETWORK`; one that only copies
   or waits inherits `SCHEDULER_HOST`. If it takes a realisation, see
   "Half-written files" in `runbook.md`.

## Run each event more than once (variants)

With and without topography, several resolutions, several source models.

**Separate sets** when the variants share nothing expensive: `scenarios_a/`
and `scenarios_b/`, each installed on its own. No flow changes.

**Cylc task parameters** when they share the rupture, stations and HF. No
Jinja2 branching is needed:

```
[task parameters]
    topography = topo, notopo
    [[templates]]
        topography = _%(topography)s
```

```
# One realisation chain per event, then a copy per variant.
... => generate_station_coordinates => derive_lf_realisation<topography> => generate_stoch => hf_sim
derive_lf_realisation<topography> => generate_velocity_model<topography>
srf_to_hdf5 & generate_velocity_model<topography> & size_sw4 & build_sw4[^] => sw4<topography> => lf_to_xarray<topography>
sw4<topography>:start => record_sw4<topography>
lf_to_xarray<topography> & hf_sim => bb_sim<topography> => im_calc<topography>
```

- Each variant gets its own directory and realisation copy. Cylc sets
  `$CYLC_TASK_PARAM_topography` in a parameterised task, so a family can
  set `LF_DIR = $CYLC_WORKFLOW_SHARE_DIR/$EVENT/$CYLC_TASK_PARAM_topography`
  and `LF_REALISATION = $LF_DIR/realisation.json`.
- `derive_lf_realisation<topography>` is where the variant is made: a
  script in `bin/` that copies the event's realisation and changes it (the
  topography campaign's removed SW4's `topography` command and fitted the
  model under a flat surface).
- One variant's resources: a section for that value only, after the general
  one, in the flow and in every site file: `[[sw4<topography=topo>]]`.
  Topography roughly doubles SW4's time and needed about 1.7x the memory.
- Per-variant job shapes: one table per variant
  (`sw4_<site>_<variant>.txt`) read by `size_sw4<topography>`.
- Uploads and the manifest's `RESULTS` gain the variant's directory.

This touches most of the flow and both site files. Do it on a branch, keep
`just check` passing at each step, and run a one-event set before the
campaign.

A third way, used for source-model comparisons: each variant is its own
line of `events.txt` (`<event>_rsqsim`, `<event>_generator`), sharing one
velocity model built once. It keeps the flow unparameterised at the cost of
a check that the variants share a domain.

## A trial of a few events

Make a small set (a directory with those events, their `list.txt` and
their lines of the job-shape tables). It installs as its own workflow,
`<name>/<set>`, apart from the campaign. Older campaigns passed
`--set EVENTS=[...]` instead; that needs Jinja2 branches, which the
template forbids.

## Realisations that don't come from the recipe

Keep `just realisation SET EVENT` as the one place that says how a
realisation is made, so "how were these made?" has one answer.

- **Published source inversions, hand-built scenarios.** Keep the source
  files in the repository (`<set>/<event>/source_*`), with a script in
  `scripts/` that turns them into a realisation, called by the recipe. Say
  in the README which paper and table each came from.
- **Hand patches** (a different stress parameter, a moved hypocentre). A
  small script per patch, applied by a recipe after the realisation is
  made, each saying why it exists. Never edit a `realisation.json` by hand:
  its log trail records the commands that made it, and a hand edit is
  invisible.
- **A hypocentre or parameter study.** Each placement is its own event
  directory (`<event>/north`, `<event>/south`). If it reuses earlier runs,
  record that their pins differ from the new ones; mixing SW4 builds within
  one comparison was a regret.
- **Planes and tectonic types from a table.** A CSV in the repository that
  the recipe looks the event up in, instead of the recipe's defaults.

## Migrating realisations to a new workflow release

A realisation made at one ucgmsim-workflow release may be refused by a
later one. Use the pinned release's own `migrate`, on a whole set with one
defaults version:

```
uvx --python 3.13 --from ucgmsim-workflow==<workflow_version> --with 'zfpy!=1.0.1.post0' \
    migrate <set> <defaults_version> --glob realisation.json --check   # what would change
```

and without `--check` to do it. It fills missing sections and keeps values
that differ from the defaults unless told `--overwrite`, which also resets
what makes an event itself (its tectonic type, for one); don't use it
blindly. If realisations are cheap to make, remaking them at the new
release is cleaner than migrating. Either way it is a new pin: not inside
a running set.

## After the run: results, IMDBs, analysis

The flow ends at uploaded results. Analysis is recipes that read the
uploads, so it can be rerun without a cluster.

- `just results SET EVENT` downloads an event's uploads.
- Every event's IMs are an IMDB in a hive partition,
  `<upload_url>/<set>/imdb/event_id=<event>/imdb.duckdb`. DuckDB reads them
  as one table:

  ```sql
  SELECT * FROM read_duckdb('<set>/imdb/*/imdb.duckdb', table_name = 'records',
                            hive_partitioning = true);
  ```

  Integer ids are numbered per file, so join on `event_id` with them.
- Validation campaigns also upload `<set>/slices/event_id=<event>/slice.parquet`:
  observation stations only, long format, simulated and GMM values with
  event and site metadata, for residuals.
- To read many events without downloading them, mount the upload read-only
  (`rclone mount <upload_url>/<set> <dir> --read-only --vfs-cache-mode full
  --vfs-cache-max-size 4G`) and point the analysis at the mount.
- One-off analysis scripts live in `scripts/`; a growing analysis becomes
  its own uv project beside the flow.

## A solver other than SW4

The template runs SW4. EMOD3D campaigns exist but are not templated, and
they lack the template's pins, manifest and checks. The tasks that change:

- `generate_velocity_model`: `generate-velocity-model ... --use-nzcvm`, then
  `hdf5-to-emod3d`, then `compress-vm`.
- `sw4` becomes `create_e3d_par` (`create-e3d-par <realisation> <srf>
  <velocity model> <stations> <LF dir>`) and `emod3d` (`mpirun $EMOD3D
  -args par=<LF dir>/e3d.par`).
- `lf_to_xarray`: `lf-to-xarray <LF dir>/OutBin ...`, plus `merge-ts`.
- The SRF comes from `realisation-to-srf`.

Keep everything outside the low-frequency branch, keep `size_*`/`record_*`
and the site functions under the solver's name, and ask the person for a
working EMOD3D flow to take the exact commands from. Don't write them from
this list alone.

## Inside a paper repository

A paper repository (workflow, analysis, manuscript in one commit) holds the
campaign as its `workflow/` directory with its own justfile; the paper's
root justfile forwards to it. Generate the campaign into `workflow/`.

## Bringing an older repository into line

Don't rewrite a running campaign. Otherwise generate a fresh copy beside
it, move the realisations in as a set, port what is specific (extra tasks,
pins, recipes) onto the template's flow, and compare `cylc config` of both
before retiring the old one. In the old flow, look for Jinja2 `if`/`for`
(move to site files, `--set`, tables or task parameters), pins read out of
the flow by `sed`, per-set `--set` override tables, and costing code.
