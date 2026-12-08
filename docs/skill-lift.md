---
layout: default
title: Skill Lift
description: How this repository measures Skill Lift, how to run the harness, and what the numbers do and do not prove
---

# Skill Lift

**Status: the harness exists, the numbers do not.** No Skill Lift measurement has
been published for this repository yet. What follows is the machinery, the cost
model, and how to read a report once someone runs it with a model budget. Any
number quoted from this repository before that happens came from the offline
stub, and the stub is not a measurement.

## What Skill Lift is

Skill Lift is the paired difference in task pass rate between running an agent
**with** a skill mounted and running the same agent **without** it:

    lift = pass_rate(with skill) - pass_rate(without skill)

The pairing is what makes the number meaningful. Running a skill and running
the same task without one are two halves of one experiment; the difference
between them is the only part that belongs to the skill.

This repository already ships the eval cases that such an experiment needs: one
`evals/evals.json` per skill, with prompts in the user's voice, an
`expected_output`, and machine-checkable assertions. Until now those files
were only **structurally** validated by `scripts/ci_check_evals.py`. They were
never executed. `scripts/eval_skill_lift.py` is the part that executes them.

## Why this repository needs it

Two published results make the gap concrete:

- SkillsBench ([arXiv:2602.12670](https://arxiv.org/abs/2602.12670)) ran a
  paired evaluation over 87 tasks and found **13 tasks that got worse** once a
  skill was attached. A skill can be a net negative, and a case suite that only
  checks "did the skill trigger" cannot see that.
- [Vercel's agent evaluation](https://vercel.com/blog/agents-md-outperforms-skills-in-our-agent-evals)
  measured that in **56% of scenarios no skill was invoked at all** - the model
  picked a different skill, or none, because two descriptions overlapped.

Both failures are invisible to the current checks. The first is a task-quality
failure, the second is a routing failure. The harness measures both.

## The two modes

### `--mode routing` (cheap, highest value)

For every eval case the model is shown the catalogue of installed skills (name
and description, read from `SKILL.md` frontmatter - the same listing a host
puts into the model context at session start) plus the user prompt, and is asked
which single skill to load, or none.

The answer is scored against the case's `should_trigger` / `should_not_trigger`
assertions:

| Case kind | Assertion | Scored as correct when |
|---|---|---|
| positive | `should_trigger` | the owning skill is selected |
| near miss | `should_not_trigger` | the owning skill is **not** selected |
| near miss with a named sibling | `should_not_trigger` plus a sibling skill named in `expected_output` | that sibling is selected (strict accuracy) |

Reported metrics:

- **Routing accuracy** - correct decisions over all gradeable cases.
- **Strict accuracy** - near-miss cases only count as correct when the model
  picked the sibling skill the case names. A model that answers "some other
  skill" is right in the weak sense and wrong in the useful one.
- **Abstention rate** - how often the model selected no skill at all. This is
  the Vercel failure mode in one number.
- **Per-skill precision and recall**, computed against each case's true label
  (the owning skill for a positive case, the named sibling for a near-miss
  case). Near-miss cases that do not name a sibling are *ambiguous*: they count
  towards the overall accuracy but not towards per-skill precision or recall.
- **Confusion pairs** - which skill took a case that belongs to another one.
  This is the "skill stealing" signal, and the table is sorted by frequency.

Cost: one short request per case.

### `--mode task` (expensive)

The case prompt is run through an agent twice - once with the skill mounted,
once without - and both outputs are graded against the case's `behavior` and
`output_contains` assertions.

- `output_contains` is graded deterministically (case-insensitive substring
  check).
- `behavior` is graded by a judge model, which is given the assertion and the
  candidate output and answers `{"passes": true|false}`. The judge is noisy.
  Treat a behaviour-only verdict as weaker evidence than a substring check.

Reported metrics: pass rate with skill, pass rate without skill, the lift, and
the counts of cases that **improved**, **regressed** (passed without the skill,
failed with it - the SkillsBench failure mode) and stayed unchanged.

Cost: three requests per case (two agent runs plus one judge call), and the
with-skill condition additionally carries the skill's `SKILL.md`.

This mode needs an agent harness and a model budget. It is not a CI-friendly
check. When the selected backend cannot run, the harness fails loudly with a
message instead of skipping the case - a benchmark that quietly verifies
nothing is worse than no benchmark.

## How to run it

All commands are run from the repository root.

    # 1. Validate the eval files and print the plan. No model is called.
    python scripts/eval_skill_lift.py --dry-run

    # 2. Routing, offline. Deterministic, synthetic, labelled as a smoke run.
    python scripts/eval_skill_lift.py --mode routing --backend stub --max-cases 5

    # 3. Routing, real model. Needs ANTHROPIC_API_KEY in the environment.
    export ANTHROPIC_API_KEY=...
    python scripts/eval_skill_lift.py --mode routing --backend anthropic \
        --output report.json

    # 4. Routing, agent CLI on PATH (claude -p or codex exec).
    python scripts/eval_skill_lift.py --mode routing --backend cli

    # 5. Task mode, paired with-skill / without-skill runs.
    python scripts/eval_skill_lift.py --mode task --backend anthropic \
        --max-cases 10 --output report.json

    # 6. Regenerate the Markdown summary from a saved report.
    python scripts/eval_skill_lift.py --report report.json

Useful flags:

| Flag | Meaning |
|---|---|
| `--skills a,b,c` | only run the eval cases of these skills |
| `--installed a,b,c` | the model only sees these skills; the rest are treated as not installed |
| `--max-cases N` | run at most N cases (round-robin across skills, so the sample stays spread out) |
| `--cache PATH` | JSONL response cache; re-runs are free and the file is an audit trail |
| `--no-cache` | bypass the cache entirely |
| `--output report.json` | write the JSON report |
| `--report report.json` | print the Markdown summary of a saved JSON report |
| `--min-routing-accuracy`, `--min-lift` | exit non-zero when the measurement falls below the threshold |
| `--enforce-thresholds` | also enforce thresholds for the stub backend (off by default) |
| `--judge-backend` | grade behaviour assertions with a different backend than the one that ran the task |
| `--include-references` | in task mode, inline the skill's `references/*.md` as well |

`--installed` is how the repository's "install 2-3 skills per workflow" claim
gets tested: a skill that is not installed cannot be routed to, so the report
shows what happens to the cases of the skills you left out.

### Backends

| Backend | Needs | Network |
|---|---|---|
| `anthropic` | `ANTHROPIC_API_KEY` | yes |
| `openai` | `OPENAI_API_KEY` | yes |
| `cli` | an agent CLI on PATH (`claude -p`, `codex exec`, or `--cli-command`) | depends on the CLI |
| `stub` | nothing | no |

The default backend is `stub`, so the harness never touches the network unless
you explicitly select a networked one. API keys are read from the environment
only; they are never printed, logged, written to the cache or written to the
report.

The `stub` backend is a deterministic keyword-overlap heuristic. It exists so
the harness can be exercised in tests and on a machine with no key. Every report
it produces is labelled `STUB SMOKE RUN`, its numbers are marked synthetic, and
the thresholds are **not** enforced for it - a badge that checks a synthetic
number verifies nothing.

### How the "with skill" condition is built

- `anthropic` / `openai`: the skill's `SKILL.md` body is placed in the system
  prompt. This is a **proxy** for a mounted skill, not a full agent harness.
- `cli`: the skill directory is copied into a temporary working directory
  (`.claude/skills/<name>/` by default, see `--skill-mount-dir`) and the agent
  CLI runs there. The baseline runs in an empty directory so that this
  repository's own `skills/` directory cannot leak into the without-skill
  condition.

Read a task-mode number as "with the skill's instructions in context" unless
the run used the `cli` backend.

## Cost model

- Routing mode: **one request per case**. The skill catalogue is repeated in
  every request, so the catalogue size is the main token driver - which is also
  why the catalogue budget that `scripts/validate_skills.py` enforces matters
  for real runs.
- Task mode: **three requests per case** (two agent runs plus one judge call),
  and the with-skill condition carries the skill's `SKILL.md` on top.
- `--dry-run` prints the exact number of planned calls, the cache location and
  the cost driver for the mode you selected, without calling anything.
- The response cache (`--cache`, default `.eval_cache/skill_lift_cache.jsonl`)
  stores one JSON object per request. A second run with the same arguments and
  the same catalogue costs nothing and produces the same report. The cache is
  also the audit trail: it records the backend, the model, the case id, a hash
  of the request and the raw reply.
- The cache directory is generated, not source. Point `--cache` somewhere else
  if you would rather not keep it in the working tree, and keep the default
  path out of version control.

## How to read the report

The JSON report records the backend, the model, the timestamp, the seed, the
catalogue size, the installed subset, the exact case ids, and the per-case
results. The Markdown summary is the readable view of the same data.

Read it in this order:

1. **Is it a stub run?** If the banner says `STUB SMOKE RUN`, stop. There is no
   measurement in that report.
2. **Routing accuracy and abstention rate.** Low accuracy means the
   descriptions do not discriminate. A high abstention rate means the model
   does not trust the catalogue - the Vercel failure mode.
3. **The confusion table.** It names the skills that steal each other's
   requests. That is the list to fix first, and it is a description problem,
   not a model problem.
4. **Per-skill precision and recall.** A skill with high recall and low
   precision is being over-triggered; the opposite means its description is too
   narrow to be found.
5. **Lift, and the improved / regressed counts.** A negative lift means the
   skill is currently a net negative for that case - exactly the SkillsBench
   finding, measured locally.

## What the numbers do and do not prove

They **do** show:

- whether the catalogue as written lets a model pick the right skill,
- which skills steal each other's requests,
- how often no skill is invoked at all,
- whether mounting a skill changes the answer for a given case.

They **do not** show:

- that a scientific pipeline ran. The eval cases are prompts, not executable
  tasks; task mode measures the quality of the answer, not whether a pipeline
  was executed correctly.
- that a behaviour judgement is objective. Those verdicts come from a judge
  model and carry its noise.
- that a difference is meaningful at small N. With a few dozen cases, one
  case is worth several percentage points. Read the improved / regressed
  counts before the percentage.
- anything about other hosts, other models, or other skill catalogues. The
  routing number is a property of this catalogue and this model.

## Reproducing a run

    python scripts/eval_skill_lift.py --dry-run
    python scripts/eval_skill_lift.py --mode routing --backend anthropic \
        --seed 20240917 --cache .eval_cache/skill_lift_cache.jsonl \
        --output report.json
    python scripts/eval_skill_lift.py --report report.json

The seed, the model name, the backend and the exact case ids are recorded in
the report, and the cache holds the raw responses, so a run can be repeated
and audited rather than merely believed.

## Exit codes

| Code | Meaning |
|---|---|
| 0 | the run completed and the thresholds (if any) were met |
| 1 | a threshold was not met - `--min-routing-accuracy` or `--min-lift` |
| 2 | configuration error: no API key, no agent CLI, malformed eval file |
| 3 | the harness could not complete every case (for example the judge failed) |

The thresholds are what makes the harness usable in CI later. They are not
enforced for the stub backend, and a run without thresholds always exits 0.

## Where this lives

- `scripts/eval_skill_lift.py` - the harness.
- `tests/test_eval_skill_lift.py` - the tests: no network, no model calls, the
  `stub` backend only.
- [BENCHMARK.md](../BENCHMARK.md) - the repository's measured results, and the
  section that lists what is still not measured.
