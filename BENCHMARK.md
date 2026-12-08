# Benchmark

This file records **measured** results. Every number comes from an automated test in this
repository and can be reproduced with `make test` or `pytest tests`.

It follows the `BENCHMARK.md` convention of
[NVIDIA Verified Skills](https://docs.nvidia.com/skills): state the conclusion, the measured
change, and the method behind each measurement.

---

## 1. Backend agreement

### Conclusion

The built-in pure-Python / NumPy statistics and the official reference implementations
(Bioconductor DESeq2, scanpy) are **statistically equivalent** — the differences sit inside
numerical noise, with no systematic bias.

This is the most important correctness guarantee in the repository. If the built-in
implementation drifted from the reference, every downstream conclusion would be untrustworthy;
so this comparison is **enforced in CI**, not optional.

> **On the size of that implementation.** Earlier revisions of this file quoted "43,507 lines of
> self-written implementation". That figure could not be reproduced from the repository, so it
> has been **removed rather than replaced** with a different unverifiable number.
>
> This is deliberate: a line count in a benchmark file goes stale the moment a skill is added,
> and a stale number is worse than no number. If you need a size figure, measure it and quote
> the command alongside it — `cat skills/*/scripts/*.py | wc -l` counts skill scripts only,
> excluding `packages/` and `tests/`.

### Measured results

On the repository fixture (100 genes x 6 samples, 3+3 replicates):

| Measurement | Threshold | **Measured** |
|---|---|---|
| Spearman rho on log2FC ranking | > 0.95 | **1.0000** |
| Spearman rho on baseMean | > 0.99 | **1.0000** |
| Jaccard on the significant gene set | > 0.80 | **1.0000** (17 Python / 17 R) |
| Direction agreement of significant genes | all agree | **17/17** |
| Single-cell cluster-count difference | <= 1 cluster | **0** |
| ARI between the two single-cell clusterings | > 0.80 | **pass** |
| ARI against ground-truth clustering | > 0.60 | **pass** (600 cells with hand-curated truth labels) |

On this data the two backends produce **identical** differential-expression conclusions.

> These numbers are produced automatically by `tests/test_backend_agreement.py` and
> `tests/test_scrna_backend_agreement.py` and can be reproduced at any time. The thresholds
> leave headroom, so a different dataset may score slightly lower without failing — but
> **falling below a threshold means the built-in implementation is wrong**, and must be
> investigated.

### Method

- **Data**: the fixed fixture `tests/fixtures_bulk/` (3 treated + 3 control replicates, with
  counts, tx2gene, sample metadata and GO annotation)
- **Comparison**: the same data run once with `--backend python` and once with
  `--backend r`, outputs compared; the single-cell case compares `--backend numpy` against
  `--backend scanpy`
- **Metrics**: Spearman rank correlation of log2FC; rank correlation of baseMean; Jaccard
  similarity of the significant gene sets; whether the regulation direction agrees
- **Verifier**: deterministic assertions — no LLM judgement is involved

### Thresholds and rationale

| Measurement | Threshold | Why |
|---|---|---|
| Spearman rho on log2FC | > 0.95 | below this, a systematic bias is present |
| Spearman rho on baseMean | > 0.99 | same units, should agree almost exactly |
| Jaccard on significant genes | > 0.80 | disagreeing on the significant set makes the conclusion unusable |
| Direction of significant genes | 0 disagreements | an inverted direction is the most serious error possible |
| Single-cell cluster count | <= 1 cluster | an explicit promise in SKILL.md |
| ARI between backends | > 0.80 | the partition structure should agree closely |
| ARI against truth | > 0.60 | the fixture carries hand-curated labels for 600 cells |

### Reproducing

```bash
# requires Rscript + Bioconductor DESeq2
python scripts/ci_verify_backend.py --reference deseq2 \
  --test tests/test_backend_agreement.py

# requires scanpy + anndata
python scripts/ci_verify_backend.py --reference scanpy \
  --test tests/test_scrna_backend_agreement.py
```

`ci_verify_backend.py` probes whether the reference implementation is available first — **and
fails outright if it is not**, rather than letting pytest skip. A CI badge that is always green
while verifying nothing is worse than no CI at all.

### What this comparison caught

Worth recording: neither backend had ever actually run, so a batch of real defects was hiding
in them. The moment the comparison test was wired up, all of them surfaced:

| Defect | Consequence |
|---|---|
| The R backend of `bulk-rnaseq` transposed the counts matrix (DESeq2 wants genes x samples; the code passed samples x genes) | **Anyone** using `--backend r` failed immediately |
| `sc.pp.filter_cells`'s `max_pct_counts_mt` was removed in scanpy 1.10 | crashes with scanpy >= 1.10 installed |
| `sc.pp.filter_cells` accepts only one optional argument per call from 1.13 | crashes with scanpy >= 1.13 installed |
| `sc.pp.neighbors`'s `prune` argument was removed in 1.10 | crashes with scanpy >= 1.10 installed |
| `random_state` was renamed to `rng` in scanpy 1.11 | crashes with scanpy >= 1.11 installed |
| The access pattern for `uns["rank_genes_groups"]` changed | crashes with scanpy >= 1.11 installed |
| igraph 1.0 removed `Weighted_AdjacencyMatrix` | the clustering step fails outright |

None of these are edge cases: they are what happens **the moment you install a current version
of the dependency**. They survived so long because the dual-backend path had never actually
executed — the reference implementation was never successfully installed in CI, nor locally.

**Lesson**: for fast-moving upstream dependencies (scanpy, igraph, R/Bioconductor), "declared
support" is not "works". You need a comparison test that really runs.

---

## 2. Evaluation-case coverage

### Conclusion

Every skill ships evaluation cases — **87** in total — and each skill has **at least one
near-miss negative case** (`should_not_trigger`).

### Why near-miss negatives are mandatory

SkillsBench ([arXiv:2602.12670](https://arxiv.org/abs/2602.12670)) ran 87 tasks in a paired
design and found that **13 tasks performed worse with a skill attached**; and
[Vercel's first-party evaluation](https://vercel.com/blog/agents-md-outperforms-skills-in-our-agent-evals)
measured that in **56% of scenarios the skill was never invoked at all** — because two skill
descriptions overlapped and the agent picked the other one, or neither.

Near-miss negatives are the mechanism that defends against both failures: they turn "which
skill does this request belong to" into a testable assertion instead of leaving it to the
model's judgement in the moment.

### Method

- `evals/evals.json` in each skill directory, following the Agent Skills specification's
  convention for evaluation
  ([evaluating-skills.mdx](https://github.com/agentskills/agentskills))
- Each case carries `prompt` (in a real user's voice), `expected_output` (the grading basis)
  and `assertions` (checkable claims)
- Structure and coverage are validated in CI by `scripts/ci_check_evals.py`

### Composition of the cases

| Type | Count | Purpose |
|---|---|---|
| Normal request | 1+ per skill | verifies the basic capability |
| Scientific pain-point question | 1+ per skill | verifies that domain knowledge is actually used |
| Boundary and configuration | 1+ per skill | verifies parameter and threshold judgement |
| Near-miss negative | >= 1 per skill | verifies the skill does **not** steal another skill's request |
| Degradation scenario | several skills | verifies behaviour when a dependency is missing |

### Reproducing

```bash
python scripts/ci_check_evals.py --require-all
```

> **What this does not prove.** These cases are checked for structure and coverage, not
> executed. Passing this check says the test suite is well formed — it does not say the agent
> routes correctly. See section 5 and `docs/skill-lift.md`.

---

## 3. Spec conformance

### Conclusion

Every skill passes Agent Skills specification validation with **0 errors and 0 warnings**.

Validation covers: required frontmatter fields; `name` matching the directory name and being
valid kebab-case; `description` length and trigger phrasing; `metadata` as a string-to-string
map; the eight required sections; script syntax and hardcoded paths; non-empty `references/`;
presence of `requirements.txt`.

### Additional repository-level gates

| Check | Script | What it intercepts |
|---|---|---|
| Skill-list budget | `validate_skills.py` | when name+description exceeds 8,000 characters in total, the least-used skills lose their descriptions and can never trigger |
| Cross-harness compatibility | `ci_harness_check.py` | a description over 1,024 characters makes some hosts **not load the skill at all**; a frontmatter field outside the spec makes packaging fail |
| Version sync | `ci_version_sync.py` | version drift across plugin.json / pyproject.toml / CITATION.cff |
| Repository consistency | `ci_consistency_check.py` | README badges, skill listing and REGISTRY disagreeing with the disk |
| Evaluation coverage | `ci_check_evals.py` | a skill with no eval file, or with no near-miss negative |

### Reproducing

```bash
python scripts/validate_skills.py --strict
python scripts/ci_harness_check.py
python scripts/ci_version_sync.py
python scripts/ci_consistency_check.py
python scripts/ci_check_evals.py --require-all
```

---

## 4. Graceful degradation

### Conclusion

In a subprocess where numpy / pandas / scipy / matplotlib / seaborn are all blocked, **every
skill's entry script still responds to `--help`**.

This is what makes the repository's "capability does not depend on dependencies" claim
concrete: in an environment without a scientific stack the skills remain usable, just with
reduced precision or speed.

### Reproducing

```bash
python scripts/ci_smoke_no_deps.py
```

---

## 5. What is NOT measured

Stated plainly, because a benchmark that only lists wins is marketing:

- **End-to-end agent task success.** Section 2 is coverage at the level of case *design*. A
  paired with-skill / without-skill run in a real agent is required to obtain the pass-rate
  difference (Skill Lift). That needs a model budget, and **no Skill Lift number has been
  published for this repository.** A harness for measuring it is being added
  (`scripts/eval_skill_lift.py`, documented in `docs/skill-lift.md`); until it has been run
  end to end, treat its existence as unverified and its output as absent. See
  [GROWTH.md](https://github.com/ssinder/bioinformatics-agent-skills/blob/main/GROWTH.md) §7 for the verification status of everything this branch adds.
- **Alignment with external benchmarks such as BixBench.** The fixtures here are
  self-constructed and do not match a public benchmark's difficulty distribution.
- **Performance at realistic scale.** The fixtures are small (100 genes / 600 cells) — enough
  to verify statistical agreement, not enough to characterise runtime on real data.

---

## 6. Citation

When citing this repository, also cite the software entry in [CITATION.cff](CITATION.cff).
The methodological basis of each individual skill is in its `references/methodology.md`.
