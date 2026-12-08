# Growth playbook

A maintainer-facing document. It records **where this project actually stands**, **who it is
competing with**, and **the specific, verified actions** that move usage — with the evidence
behind each claim. Nothing here is a forecast; every number was read from a live source on
2026-12-06 and is attributed.

---

## 1. Where the project stands

| Signal | Value | Source |
|---|---|---|
| GitHub stars | 94 | GitHub API, `ssinder/bioinformatics-agent-skills` |
| Forks | 8 | GitHub API |
| Open issues | 6 | GitHub API |
| **Installs via the skills CLI** | **81 total, across all skills** | [skills.sh listing](https://skills.sh/ssinder/bioinformatics-agent-skills) |
| Listed in `awesome-genomic-skills` | **No** | README of [GoekeLab/awesome-genomic-skills](https://github.com/GoekeLab/awesome-genomic-skills) |
| Listed in `awesome-bio-agent-skills` | **No** | README of [BioTender-max/awesome-bio-agent-skills](https://github.com/BioTender-max/awesome-bio-agent-skills) |

**The number that matters is 81 installs, not 94 stars.** Stars are a lagging indicator of
usage; installs are the leading one. A project with strong engineering and 81 installs has a
distribution problem, not a quality problem — and distribution problems are cheaper to fix.

## 2. Who this is competing with

| Project | Stars | Forks | Scale | Note |
|---|---:|---:|---|---|
| [K-Dense-AI/scientific-agent-skills](https://github.com/K-Dense-AI/scientific-agent-skills) | 59,694 | 5,209 | 177 skills + 100+ databases | The category leader. Self-describes as "used by 250,000+ scientists" and as *validated* skills. |
| [google-deepmind/science-skills](https://github.com/google-deepmind/science-skills) | ~2.7k | — | ~36 skills | Official vendor pack; carries brand trust. |
| [ClawBio/ClawBio](https://github.com/ClawBio/ClawBio) | — | — | 63 skills | Closest *structural* competitor: bioinformatics-native, executable pipelines, demo data, tests. |
| [GPTomics/bioSkills](https://github.com/GPTomics/bioSkills) | — | — | 536 skills | Reference guides, not executable pipelines. |
| **this project** | 94 | 8 | 17 skills on `main` | Dual-backend verification against DESeq2/scanpy, 87 routing eval cases, EDAM annotations. |

> **Snapshot caveat.** The row for this project describes the shipped catalogue. The branch
> this file ships on adds tooling — a five-minute first run, the Skill Lift harness, a
> container image — but **no new skills**: every addition is listed in §7 with its
> verification status, and none of it should be advertised externally until that status
> says verified.

Two honest readings of that table:

1. **On evidence, this project is ahead of most of the field.** Cross-checking a built-in
   implementation against Bioconductor DESeq2 and scanpy in CI is stronger than a "validated"
   claim with no published method. Almost nobody does it.
2. **On distribution, it is invisible.** The leader has 600x the stars. Quality has never been
   the binding constraint here.

So the strategy is not "build more" — it is "make the existing evidence legible, and put it
where the audience already is".

## 3. Distribution actions, in order of leverage

### 3.1 Get listed in the two authoritative awesome lists (highest leverage, ~1 hour)

Neither list contains this repository today. Both are where a bio agent user goes to find
skills, and both are curated by people who read the entry text.

**a) [GoekeLab/awesome-genomic-skills](https://github.com/GoekeLab/awesome-genomic-skills)** — 140 stars, 37 forks, the de-facto map of the bio agent-skills ecosystem.

Its [CONTRIBUTING.md](https://github.com/GoekeLab/awesome-genomic-skills/blob/main/CONTRIBUTING.md) states the process and the exact entry format:

1. Fork, create a branch, add the entry to the right section of `README.md`, open a PR.
2. Section: **Bioinformatics and Genomics Agent Skills**.
3. Format: `- [Repository Name](URL) - Short description explaining what it does and why it is useful.`
4. Inclusion criteria: relevance to AI coding agents + genomics/bioinformatics; actively
   maintained and well documented; not archived or abandoned.

Suggested entry — **describes `main` only** (adapt before submitting; the maintainers edit these):

```markdown
- [BioinfoAgent Skills](https://github.com/ssinder/bioinformatics-agent-skills) - Agent Skills for computational biology (RNA-seq, single-cell, protein structure, MD, docking, peptide design, literature mining, publication figures). Pure-Python cores that degrade gracefully without the scientific stack, with built-in statistics cross-checked against Bioconductor DESeq2 and scanpy in CI.
```

> **Do not submit an entry that mentions any skill not yet validated.** An awesome-list entry
> is a claim about the repository, and a claim that fails on first click costs more trust than
> the listing is worth. Only extend the entry once §7 marks the relevant skills verified.

Note: `Physalia86/awesome-genomic-skills` is a **0-star fork** of GoekeLab's list. Submit to
the upstream, not the fork.

**b) [BioTender-max/awesome-bio-agent-skills](https://github.com/BioTender-max/awesome-bio-agent-skills)** — 235 stars, 42 forks, aggregates 1,723 skills from 22 source repositories, CC0, with an npm installer (`bioskill`) and an `awesome-lint` CI workflow.

It has **no CONTRIBUTING.md** (404 at the time of writing), so the path is: open an issue
asking to be added as a **source repository** in its `## Sources` table, and offer the
machine-readable index it needs (skill name, description, category, source repo). Its source
table already lists K-Dense-AI, ClawBio, omics-skills and others — being added puts every
skill in front of that list's audience at once.

### 3.2 Fix the first five minutes

The skills.sh listing shows the top skill has **6 installs**. A visitor who lands on the repo
currently has to install Python dependencies before seeing any value. The intended fix is an
`examples/quickstart/` path: one command, standard library only, real output, verified against
committed expected results.

**Status: verified — see §7.** It runs on the standard library alone, exits 0 on a fresh run,
on a second run into a different directory, and with the scientific stack blocked.

### 3.3 Publish the Skill Lift numbers

The single most differentiating claim this project can make is not "we have N skills" — the
leader has 177. It is: **"with our skills, agents pass tasks they otherwise fail, and here is
the measured delta."** The repo's own BENCHMARK.md admits this was never measured.

**Status: the harness is built and verified (see §7), but no number has been measured.**
Building the instrument and publishing a measurement are different claims, and only the
second one earns trust. Running it needs a model budget; until that happens this repository
has no Skill Lift figure, and the stub backend's output is explicitly labelled synthetic.

Two published findings make this urgent rather than nice-to-have: SkillsBench
([arXiv:2602.12670](https://arxiv.org/abs/2602.12670)) found 13 of 87 tasks got *worse* with a
skill attached, and Vercel measured that in 56% of scenarios a skill was never invoked at all.
A project that measures and fixes those two failure modes earns trust that a larger catalogue
cannot buy.

### 3.4 Refresh stale third-party metadata

At least one third-party directory ([agentrigs.dev](https://agentrigs.dev/r/ssinder/bioinformatics-agent-skills))
renders this repo with a stale skill count and a low quality/guardrails score. These pages are
often what a newcomer sees first. Claim and correct them where the directory allows it.

### 3.5 bio.tools registration

`docs/biotools.json` already exists for exactly this purpose: bio.tools IDs are reused by
Bioconda, BioContainers, Galaxy and Debian Med, so one registration propagates down a whole
distribution chain. Regenerate it after any skill change with
`python scripts/export_biotools.py --output docs/biotools.json`.

## 4. A naming collision to be aware of

`YuliaNuzhnenko/bioinformatics-agent-skills` is an **independent** repository (not a fork)
with the same name, 10 stars, last pushed 2026-08-08. Nothing to do legally, but it means the
generic name is not a differentiator: the repo description, topics and the first screen of the
README have to carry the positioning, because the name will not.

## 5. What is deliberately not on this list

- **Chasing the leader's skill count.** The ROADMAP already commits to depth over breadth, and
  the evidence supports it: 81 installs across 17 skills is a conversion problem, not a
  catalogue-size problem.
- **Paid promotion.** The audience is researchers; a launch on a general tech forum converts
  poorly. The bio-specific lists in 3.1 and a preprint are the channels that match the users
  who actually install skills.
- **A hosted service.** Explicitly out of scope in the ROADMAP.

## 6. How to know whether any of this worked

Track these, in this order:

1. **Installs on skills.sh** — the leading indicator. Baseline: 81.
2. **Stars** — the lagging indicator. Baseline: 94.
3. **Forks and issues** — the signal that people are actually building on it. Baseline: 8 / 6.
4. **Skill Lift published** — binary, and the strongest credibility asset available.

Re-read the baselines from the GitHub API and the skills.sh page rather than from memory; this
file records a snapshot, not a live dashboard.

---

## 7. Verification status of everything this branch adds

This section exists so that no unverified claim in this document can be mistaken for a verified
one. Each row is updated only after the corresponding acceptance command has actually been run
and its output read.

| Item | Claim it would support | Status |
|---|---|---|
| `examples/quickstart/` | §3.2 — a five-minute, stdlib-only first run | **Verified.** A fresh run, a second run into a different directory, and a run with numpy/pandas/scipy/matplotlib/seaborn blocked all exit 0 with 12 checks passing; `ruff` clean. |
| `scripts/eval_skill_lift.py` + `docs/skill-lift.md` | §3.3 — the Skill Lift harness exists | **Verified as an instrument; no measurement exists.** 38 tests pass; `ruff` clean; `--dry-run` exits 0 with zero network calls and reports 17 skills / 87 cases; `ci_docs_check.py` passes; the site nav entry and the `.eval_cache/` ignore rule were added. It has never been run against a model, so this repository still has **no Skill Lift number to cite**. |
| Description-budget gate (`test_budget_headroom`) | whether every skill can be installed at once without the host dropping descriptions | **Verified.** The total is 6,778 against the 7,000 soft limit — 222 characters of headroom. **No existing skill's routing description was modified**: an earlier compression pass was reverted together with the skills that had motivated it, because the repository has no automated routing test that could have caught a trigger regression. |
| Repo-wide `ruff check skills packages scripts tests` | the CI lint gate | **Verified.** The exact CI command exits 0 with no findings. |
| Full test suite | the CI test gate | **Verified.** Exit 0, no failures (1,005 tests), including `test_packaging` once the `build` module is available. |
| `Dockerfile` + `.github/workflows/docker.yml` | a reproducible container environment | **Verified in CI.** The image builds on GitHub Actions and every registered skill's `--help` runs inside it. It was never built on the local machine (no Docker daemon there), so the build itself is attested only by CI. |
| The validator's description-budget gate | whether the budget is enforced at all | **Verified.** It was dead code on `main`: `_collect_listing_cost` passed an already-parsed dict to `yaml.safe_load`, which always raised and was swallowed, so the total was always 0 and the gate returned early. Fixed, with a regression test that recomputes the cost independently. The gate now reports the real total (6,778 for the 17 shipped skills). |
| Docs translated to English | English-first documentation | **Verified.** `build_docs_index.py --check`, `ci_docs_check.py`, `ci_consistency_check.py` and `ruff` all pass on the final 17-skill state. |
| Tests no longer hardcode the skill count | adding a skill stops breaking unrelated tests | **Verified.** The three affected modules count the skill directories on disk instead of a literal, and the full suite passes. |
| Contributor scaffold path repaired (`bootstrap_cli` exported, accepts `parser=`) | a new contributor can scaffold a skill that actually runs | **Verified.** `tests/test_scaffold_contract.py` passes (5 tests), and a scaffolded entry script was run end to end: `--help` exits 0 and shows `--input` / `--output` alongside the shared options. |
| The description-rewrite tool (`scripts/set_skill_description.py`) | whether descriptions can be changed safely | **Fixed, with regression tests.** It rebuilt SKILL.md as `"---" + frontmatter + "---" + body`, but `split_frontmatter` returns the frontmatter without surrounding newlines, so the closing delimiter was appended to the last frontmatter line. Every rewritten file was silently corrupted and could no longer be parsed. The write is now a testable function with 4 regression tests. |
| The PR Skill Scan workflow (`.github/workflows/pr-skill-scan.yml`) | whether every PR that touches `skills/` can be checked | **Fixed.** The workflow wrote a multi-line `$GITHUB_OUTPUT` with a heredoc opener but never wrote the closing `EOF` line, so GitHub rejected the step with "Matching delimiter not found 'EOF'" — **every PR touching `skills/` was red**. A shallow clone also made `git diff <base> <head>` return nothing, so the scan silently covered zero skills. Both are fixed (single-line output, `fetch-depth: 0`, and a self-check that fails when files under `skills/` changed but no skill could be extracted). A regression test in `tests/test_workflow_contract.py` guards the output-file syntax across all workflows. |
| The shared-layer change itself (`packages/bioagent_core/cli.py`, `__init__.py`) against the 17 shipped skills | nothing in the existing catalogue breaks | **Verified.** All 17 existing REGISTRY entry scripts respond to `--help` with exit 0 (17 checked, 0 failures); `bioagent --list` runs; `bootstrap_cli` / `cli_parser` / `run_cli` all import from the package root. The full test suite passes with no failures. |
