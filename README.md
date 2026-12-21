# ucgmsim skills

Claude Code skills for working on ucgmsim repositories, packaged as a plugin marketplace.

## Install

In Claude Code:

```
/plugin marketplace add ucgmsim/skills
/plugin install ucgmsim@ucgmsim
```

Skills are then available as `/ucgmsim:<skill>`.

## Skills

| Skill | Purpose |
| --- | --- |
| `release` | Cut a GitHub release (and trigger the PyPI publish) for a ucgmsim repo, with release notes in the house style. |
| `cost-realisations` | Core-hour cost (central and cautious) of a batch of SW4 or EMOD3D realisations on Cascade, Mahuika, RCH or MareNostrum 5, conditioned on the flow.cylc; also job shapes, walltimes, request lints and a queue-based campaign duration. |
| `simulation-workflow` | Start, run, repair and reproduce simulation campaigns generated from `ucgmsim/simulation_workflow_template` (Cylc flow and justfile on Cascade or Mahuika): what to settle first, getting a login node ready (the Cylc monitor included), a runbook for failures, a cookbook of variations, tuning, and tracing a result through its manifest. |

## Adding a skill

Add `plugins/ucgmsim/skills/<name>/SKILL.md` with `name` and `description` frontmatter, list it in the table above, and bump `version` in `plugins/ucgmsim/.claude-plugin/plugin.json`.
