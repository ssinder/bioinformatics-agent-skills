# Examples

One command, no installation, real scientific output.

## Run it

```bash
bash examples/quickstart/run.sh
```

Requirements: `python3` (3.9 or newer). Nothing else — no `pip install`, no network,
no scientific stack. Both demos run on the standard library alone.

## What it does

Two analyses on tiny synthetic structures:

1. **`protein-structure` on `alpha_helix.pdb`** — an 8-residue ideal alpha helix
   (phi = -57, psi = -47, omega = 180). The skill parses the PDB with its
   dependency-free parser, computes the radius of gyration, and assigns secondary
   structure with its built-in Kabsch-Sander DSSP implementation.
   Expected: 1 chain, 8 residues, 47 atoms, 100% helix.

2. **`pymol-structure-visualization` on `two_chain_complex.pdb`** — two short
   helices positioned so the interface contains one salt bridge and one pi-pi
   stacking pair. The skill computes residue-level contact geometry and classifies
   each contact. Expected: 6 contacts, 3 of them typed — 1 salt bridge,
   1 hydrophobic, 1 pi-pi.

Then `verify.py` compares the actual output against the committed expected values
and exits non-zero on any mismatch.

## The data is synthetic

Every input here is **hand-built idealised geometry**, not experimental
coordinates. The PDB headers say so in their `REMARK 900` lines. They are
regenerated deterministically by:

```bash
python examples/quickstart/tools/make_demo_inputs.py
```

Do not present these numbers as measurements of a real protein.

## What the verification checks — and what it deliberately does not

It compares **scientific values only**: chain / residue / atom counts, the sequence,
the radius of gyration, the secondary-structure fractions, and the per-type contact
counts. Timestamps, absolute paths and run durations are excluded on purpose — a
check that fails at random is a check people learn to ignore.

Floats are compared with a tolerance rather than for exact equality. If an external
DSSP binary happens to be installed, the skill uses it instead of the built-in
implementation, and the secondary-structure checks are **skipped with a notice**
rather than failing on what is really an environment difference.

## Next

- Point the same commands at your own PDB files.
- `bioagent --list` for the full catalogue.
- [Skill guides](../docs/skill-guides/index.md) for recommended combinations per
  research workflow.
