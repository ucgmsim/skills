---
name: simulation-workflow
description: Start, run, repair and reproduce ucgmsim ground-motion simulation campaigns - a Cylc workflow (flow.cylc) with a justfile that runs a set of events or ruptures through SW4, HF, broadband and intensity measures on Cascade or Mahuika/REANNZ, generated from the copier template ucgmsim/simulation_workflow_template. Use it whenever someone wants to set up or scaffold a simulation campaign, validation run, forward simulation or scenario study; is new to a cluster or has never run a simulation and needs to get ready (including the Cylc monitor); has a task, event or job that failed, timed out, ran out of memory, is stuck, or won't upload; wants to add a task, a variant (such as with and without topography), a site, events or a new pin to a repo with a flow.cylc; or needs to show which code and inputs produced a result. Use it even if they only say "run these events", "my sw4 job died" or "set up the sims" and never mention Cylc or a template.
---

# Simulation campaigns

A campaign is one git repository that answers "simulate these events": the
realisations, the container that runs them, and one Cylc workflow, one cycle
per event. Every campaign is generated from the same template,

    gh:ucgmsim/simulation_workflow_template

so its structure, checks and recipes are already there, and its own
`README.md` and `CLAUDE.md` describe them. Don't write a flow from memory and
don't restate the template. This skill is the knowledge the template can't
hold: what to decide before starting, how to get a cluster ready, what to do
when a run goes wrong, how real campaigns have differed, and how to make a
result traceable. Most of it was learned from campaigns the reader cannot
see, so prefer what is written here to a guess.

## Which part to read

| The person wants to | Read |
| --- | --- |
| start a campaign, or add a set of events to one | `references/starting-a-campaign.md` |
| get a login node ready, or has never run a simulation | `references/first-time-on-a-cluster.md` |
| deal with something that failed, hung, or looks wrong in a running campaign | `references/runbook.md` |
| add a task, a variant, another source of realisations, a site, or post-run analysis | `references/cookbook.md` |
| decide how many events and jobs to run at once, or why jobs wait | `references/tuning.md` |
| show or check what produced a result | "Reproducing a result" below |

## The shape in brief

- `justfile` is the interface: every task a person runs is a recipe, and
  `just` lists them. Settings (`name`, `site`, `upload_url`,
  `workflow_version`) are variables at its top.
- `flow.cylc` runs any set on any site. Cycle N is line N of
  `<set>/events.txt`. Its Jinja2 is substitution only (`set`, `include`,
  `{{ value }}`): what differs between clusters lives in `site/<site>.cylc`,
  between installs in `--set` flags that `just install` passes, and between
  events in a table a task reads (`<set>/sw4_<site>.txt`).
- A set is a directory: `list.txt` (what was asked for, committed),
  `<event>/realisation.json`, `events.txt` (the cycle order) and one
  `sw4_<site>.txt` per site.
- `just check` validates everything without running anything. `just
  check-site SET` tests a login node. `just install SET` starts the run and
  refuses an uncommitted tree.

## Four rules that outrank convenience

1. **Ask about monitoring before anything runs.** Campaigns report to the
   Cylc monitor at https://cylc.lispandfound.xyz. If the person has not run
   a simulation before, setting it up is part of getting ready, and they
   need a writer token: tell them, in so many words, to ask Jake Faulkner
   about it. Don't skip it because the flow works without it; an unmonitored
   run is invisible to the people who could help, and its job sizes are lost
   to the cost model. Details in `references/first-time-on-a-cluster.md`.
2. **Never invent what the run depends on.** Job shapes come from costing
   (the cost-realisations skill, if it is available), rupture ids from a
   named build of the database, cluster limits from the person or the
   cluster. If one is missing, stop and say what is needed.
3. **Always check the compute cost of the realisations, and double-check
   large events.** Cost every set before it is installed. For large events
   (about Mw 7.5 and up), don't take the planned shapes as they come: check
   every task's resources, above all memory and wall clock time, against the
   size of the rupture as well as the domain. "Large events" in
   `references/starting-a-campaign.md` says how.
4. **Say what was validated and what was run.** `just check` passing means
   the flow parses and its job scripts are clean. It does not mean a job has
   run. A report that blurs the two costs someone core-hours.

## Reproducing a result

Each event uploads a `manifest.json` last, so its presence marks a complete
upload. It names the campaign commit the workflow was installed from and any
uncommitted changes, the template version, the container's URL and SHA-256
with its `pip freeze`, the NZCVM release and files, SW4's commit and spack
spec, the site table's checksum, the installed realisation's checksum, and
every uploaded file's size and SHA-256.

To answer "what produced this?": `just results SET EVENT`, read
`results/SET/EVENT/manifest.json`, and check out `repository.commit` of the
campaign. To rerun it, install that commit: the pins travel with it. If
`uncommitted_changes` is not empty, say so; the commit alone does not
describe that run.

Keep it true: `just install` refuses a dirty tree (`dirty=yes` overrides, and
the manifest records it), pins don't move inside a set, and a file added to
the `upload` task is added to `cleanup`'s check and to `RESULTS` in
`bin/write_manifest.py` (a test checks the last).

## Working on a cluster as an agent

Follow the cluster's own rules for AI agents first (on REANNZ: scope
queries to the user, poll slowly, no unsupervised runs, no debug QoS in
workflows; use the mahuika-slurm skill if present). Submitting a campaign
spends an allocation: confirm the set, the site and the estimated
core-hours with the person before `just install`.
