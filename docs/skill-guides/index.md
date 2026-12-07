---
layout: default
title: Skill Guides
---

# Skill Guides

Every skill works on its own. Real research workflows, however, often need **two or three
skills chained together**, and installing every skill at once drags down trigger accuracy:
the host has to keep a description for every skill, so once the total outgrows its budget
the descriptions it drops leave those skills unmatched for good.

This page gives **recommended combinations per research scenario**. Each combination keeps
to two or three skills.

## How to use these combinations

1. Install only the skills your current project needs
2. The skills inside a combination can be chained in order, or called on their own as needed
3. Swap the combination when the research topic changes — there is no need to keep
   everything installed

```bash
# Example: install only the three skills of a basic transcriptome workflow
npx skills add ssinder/bioinformatics-agent-skills \
  --skill ena-download --skill bulk-rnaseq --skill scientific-figures
```

---

## Combination overview

| Scenario | Skill combination | Notes |
|---|---|---|
| [From raw data to differential expression](#1-from-raw-data-to-differential-expression) (差异表达分析) | `ena-download` → `bulk-rnaseq` → `scientific-figures` | The most common bulk RNA-seq end-to-end workflow |
| [Building a single-cell atlas](#2-building-a-single-cell-atlas) (单细胞图谱构建) | `single-cell-rnaseq` → `scientific-figures` | QC, clustering, annotation and figures |
| [Protein structure parsing and interactions](#3-protein-structure-parsing-and-interactions) (蛋白结构解析与相互作用) | `protein-structure` → `protein-interactions` → `pymol-structure-visualization` | From PDB to interaction networks and visualization |
| [Docking and conformational analysis](#4-docking-and-conformational-analysis) (对接与构象分析) | `protein-docking-hdock` → `molecular-dynamics` | Remote docking plus local dynamics validation |
| [Peptide design and screening](#5-peptide-design-and-screening) (多肽设计与筛选) | `peptide-design` → `ml-peptide-generation` | Property calculation → machine-learning generation |
| [Literature research loop](#6-literature-research-loop) (文献调研闭环) | `literature-search` → `paper-fulltext-extract` | Search and deduplicate → full-text extraction |
| [Compound and species lookups](#7-compound-and-species-lookups) (化合物与物种信息查询) | `bio-database-fetch` | A single skill is enough |

Each row keeps its original Chinese scenario name so Chinese-speaking users can still find
the workflow by searching for it.

---

## 1. From raw data to differential expression

**Scenario**: you have a BioProject accession and want to reproduce or reanalyse its
expression differences.

```bash
npx skills add ssinder/bioinformatics-agent-skills \
  --skill ena-download --skill bulk-rnaseq --skill scientific-figures
```

**Chaining**:

1. `ena-download` pulls FASTQ files by SRA/ERR/DRR accession and exports run-level
   metadata at the same time
2. `bulk-rnaseq` runs QC → quantification → differential expression → enrichment analysis
3. `scientific-figures` renders the volcano plot, the MA plot and the enrichment plots

**Key checkpoint**: the Validation section of `bulk-rnaseq` requires checking whether
`padj` is entirely `NA` — that is almost always a wrong `design` formula rather than a
problem with the data.

## 2. Building a single-cell atlas

**Scenario**: you have a 10x matrix and need QC, clustering and cell type annotation.

```bash
npx skills add ssinder/bioinformatics-agent-skills \
  --skill single-cell-rnaseq --skill scientific-figures
```

**Note**: `single-cell-rnaseq` ships a pure-Python fallback behind `--backend numpy`, so it
still produces results without scanpy. With scanpy installed, `--backend scanpy` runs the
official implementation; the two should agree closely.

**Key checkpoint**: the QC filter rate usually falls between 5% and 30% — above 50% means
the threshold is too strict.

## 3. Protein structure parsing and interactions

**Scenario**: parse a complex structure and identify the key residues at the binding
interface.

```bash
npx skills add ssinder/bioinformatics-agent-skills \
  --skill protein-structure --skill protein-interactions \
  --skill pymol-structure-visualization
```

**Chaining**:

1. `protein-structure` parses the PDB, assigns secondary structure and computes Rg and the
   shape descriptors
2. `protein-interactions` extracts residue-level interactions from PLIP XML and ranks the
   hotspot residues
3. `pymol-structure-visualization` computes the inter-chain contact geometry and emits
   PyMOL scripts

**Key checkpoint**: the output of `pymol-structure-visualization` contains a per-interaction-type
list of residue pairs — that list is what you review by hand to confirm the automatic
classification is sensible.

## 4. Docking and conformational analysis

**Scenario**: predict the complex structure of two proteins and check whether the pose is
stable.

```bash
npx skills add ssinder/bioinformatics-agent-skills \
  --skill protein-docking-hdock --skill molecular-dynamics
```

`protein-docking-hdock` submits the job to the HDOCK server and records it in a CSV, so
the result can be collected later; `molecular-dynamics` runs RMSD/RMSF/PCA analysis on the
trajectory locally.

**Key checkpoint**: the lower the HDOCK Docking Score, the better — but a single score
cannot show that a pose is reliable; the dynamics analysis has to back that judgement up.

## 5. Peptide design and screening

**Scenario**: design candidate peptides for a target and rank them.

```bash
npx skills add ssinder/bioinformatics-agent-skills \
  --skill peptide-design --skill ml-peptide-generation
```

`peptide-design` computes physicochemical properties, classifies antimicrobial activity
from GO terms and sequence features, and clusters with MMseqs2 to remove redundancy;
`ml-peptide-generation` generates candidates with PepMLM and ranks them by pseudo-perplexity.

**Key checkpoint**: fix the random seed during generation — otherwise two runs are not
reproducible.

## 6. Literature research loop

**Scenario**: run a systematic literature search for a topic and read the full texts.

```bash
npx skills add ssinder/bioinformatics-agent-skills \
  --skill literature-search --skill paper-fulltext-extract
```

`literature-search` searches across PubMed / OpenAlex / Semantic Scholar and deduplicates
the hits; `paper-fulltext-extract` converts PDFs into structured full text and builds a
corpus index.

**Note**: `paper-fulltext-extract` needs a local GROBID service — read the skill's
[Quick Start](https://github.com/ssinder/bioinformatics-agent-skills/blob/main/skills/paper-fulltext-extract/SKILL.md)
first.

## 7. Compound and species lookups

```bash
npx skills add ssinder/bioinformatics-agent-skills --skill bio-database-fetch
```

Look up physicochemical properties and CAS numbers by PubChem CID, and species lineages by
NCBI Taxonomy ID.

**Note**: the NCBI interface needs the tool/email identity registered by the project owner,
which is already built into the scripts; a personal API key is optional and only lifts the
rate limit from 3 req/s to 10 req/s.

---

## Not sure which skills to install?

Go through the [full skill list](https://ssinder.github.io/bioinformatics-agent-skills/skills/)
one by one — every skill's description states the scenarios it fits as well as the ones it
does not.
