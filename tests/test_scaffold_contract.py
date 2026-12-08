"""The contributor entry path must actually run.

These tests guard a contract that was broken for a long time and only surfaced when a
new skill was scaffolded and executed:

1. ``bootstrap_cli`` was documented in AGENTS.md, CONTRIBUTING.md and docs/SKILL_SPEC.md,
   and was used by the scaffold template, but it was **not exported** from
   ``bioagent_core`` -- so ``from bioagent_core import bootstrap_cli`` raised ImportError.
   The scaffold every new contributor is told to run produced a script that could not
   even be imported.
2. ``bootstrap_cli`` created its own parser carrying only the shared options, so a skill
   following the documented pattern had **no way to expose** ``--input`` / ``--output``.
   Skills worked around it by temporarily replacing ``cli_parser`` inside the shared
   module -- a global-state mutation that is fragile and not concurrency-safe.

Both are fixed (``bootstrap_cli`` is exported and accepts ``parser=``); these tests keep
them fixed.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "packages"))

import bioagent_core  # noqa: E402
from bioagent_core import bootstrap_cli, cli_parser  # noqa: E402


class TestBootstrapCliIsUsable:
    """bootstrap_cli must be importable the way the docs say, and usable."""

    def test_exported_from_the_package_root(self) -> None:
        """The documented import must work."""
        assert hasattr(bioagent_core, "bootstrap_cli")
        assert "bootstrap_cli" in bioagent_core.__all__

    def test_accepts_a_prebuilt_parser_with_business_arguments(self, monkeypatch) -> None:
        """A skill must be able to expose --input through bootstrap_cli."""
        seen: dict = {}

        def main(args: argparse.Namespace) -> int:
            seen["input"] = args.input
            seen["output"] = args.output
            return 0

        parser = cli_parser(prog="demo", description="demo", skill="demo")
        parser.add_argument("--input", required=True)
        parser.add_argument("--output")

        monkeypatch.setattr(sys, "argv", ["demo", "--input", "in.txt", "--output", "out"])

        exit_code = bootstrap_cli("demo", "demo", main, parser=parser)

        assert exit_code == 0
        assert seen["input"] == "in.txt"
        assert seen["output"] == "out"

    def test_without_a_parser_there_are_no_business_arguments(self, monkeypatch) -> None:
        """Documents why parser= is mandatory rather than optional sugar."""
        monkeypatch.setattr(sys, "argv", ["demo", "--input", "in.txt"])

        with pytest.raises(SystemExit):
            bootstrap_cli("demo", "demo", lambda args: 0)


class TestScaffoldTemplateMatchesTheRealPackage:
    """The generated script must import names that actually exist."""

    def test_template_imports_only_exported_names(self) -> None:
        source = (REPO_ROOT / "scripts" / "init_skill.py").read_text(encoding="utf-8")
        match = re.search(r"from bioagent_core import ([^\n]+)", source)
        assert match, "scaffold template no longer imports from bioagent_core"

        names = [n.strip() for n in match.group(1).split(",") if n.strip()]
        missing = [n for n in names if not hasattr(bioagent_core, n)]
        assert not missing, (
            f"scaffold template imports {missing} from bioagent_core, but the package "
            "does not export them -- every newly scaffolded skill would fail at import time"
        )

    def test_template_passes_a_parser_to_bootstrap_cli(self) -> None:
        """A scaffolded skill must be able to expose --input."""
        source = (REPO_ROOT / "scripts" / "init_skill.py").read_text(encoding="utf-8")
        assert "parser=_build_parser()" in source, (
            "the scaffold no longer passes a parser to bootstrap_cli, so a scaffolded "
            "skill cannot expose business arguments"
        )
        assert "def _build_parser()" in source
