"""技能规范校验器的自测试。

用一个临时构造的"坏技能"验证校验器确实能抓出问题。
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "scripts"))

from validate_skills import (
    _collect_listing_cost,  # noqa: E402
    validate_skill,  # noqa: E402
)
from validate_skills import main as validate_main  # noqa: E402


def _write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def _good_skill(root: Path, name: str = "good-skill") -> Path:
    skill_dir = root / name
    _write(
        skill_dir / "SKILL.md",
        f"""---
name: {name}
description: This skill should be used when a user needs to analyse bioinformatics data with reproducible pipelines and validated scientific methods.
license: MIT
metadata:
  version: "1.0"
  last-reviewed: "2026-10-25"
  skill-author: sinder
---

# Good Skill

## Overview
A skill that satisfies every validation rule.

## When to Use This Skill
- When analysing bio data

## Quick Start
Run it.

## Workflow
1. Step one

## Parameters
| Name | Description |

## Outputs
| File | Description |

## Validation
Check outputs.

## References
See references/methodology.md
""",
    )
    _write(
        skill_dir / "scripts" / "run.py",
        '''#!/usr/bin/env python3
"""Test script."""
import argparse


def main(args):
    print(args.input)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--input")
    main(parser.parse_args())
''',
    )
    _write(skill_dir / "references" / "methodology.md", "# Methodology\n" + "content " * 50)
    _write(skill_dir / "requirements.txt", "requests>=2.28\n")
    return skill_dir


class TestValidator:
    """校验器行为测试。"""

    def test_good_skill_passes(self, tmp_path):
        skill_dir = _good_skill(tmp_path)
        result = validate_skill(skill_dir)
        assert result.ok, [str(i) for i in result.issues]

    def test_missing_skill_md_fails(self, tmp_path):
        skill_dir = tmp_path / "no-md"
        skill_dir.mkdir()
        result = validate_skill(skill_dir)
        assert not result.ok
        assert any(i.code == "no-skill-md" for i in result.errors)

    def test_full_run_survives_a_directory_without_skill_md(self, tmp_path, capsys):
        """全量校验遇到"有目录、没有 SKILL.md"时必须报告，而不是崩溃。

        回归用例。校验器的逐技能检查会正确记下 no-skill-md 错误，但描述预算
        统计随后会去读同一个 SKILL.md，于是抛出 FileNotFoundError——一个本该
        被清晰报告的问题被一段堆栈盖住，其余技能的真实结果也看不到了。

        这不是假想场景：新增技能时目录往往先于 SKILL.md 落盘，并行开发时
        更是必然出现。
        """
        _good_skill(tmp_path, "good-skill")
        (tmp_path / "half-written").mkdir()

        exit_code = validate_main(["--skills-dir", str(tmp_path)])
        out = capsys.readouterr().out

        assert exit_code == 1, "存在缺失 SKILL.md 的技能时必须返回非零"
        assert "no-skill-md" in out, "必须报告缺失的 SKILL.md，而不是抛异常"
        assert "good-skill" in out, "其余技能的结果不能被崩溃掩盖"

    def test_listing_budget_is_actually_measured(self, tmp_path):
        """预算统计必须真的量到字符数，而不是静默返回 0。

        回归用例。`_collect_listing_cost` 早先拿 `_read_frontmatter()` 已经解析好的
        dict 再去调 `yaml.safe_load(dict)`，必然抛异常并被 `except` 吞掉，于是每个
        技能都被跳过、`total` 恒为 0，`_check_listing_budget` 随之早退——描述预算
        门禁从来没有生效过，而且**没有任何报错**。这类"永远绿但什么都没验"的门禁
        比没有门禁更危险，因此单独锁一条测试。
        """
        skill_dir = _good_skill(tmp_path, "good-skill")
        results = [validate_skill(skill_dir)]

        total, per_skill = _collect_listing_cost(results, tmp_path)

        assert total > 0, "预算统计返回 0：门禁会静默通过，等于没有"
        assert len(per_skill) == 1
        name, cost = per_skill[0]
        assert name == "good-skill"

        # 独立复算一遍，确保统计的是 name + description 的真实长度
        import yaml

        text = (skill_dir / "SKILL.md").read_text(encoding="utf-8")
        lines = text.splitlines()
        fm = yaml.safe_load("\n".join(lines[1 : lines.index("---", 1)]))
        expected = len(str(fm["name"])) + len(str(fm["description"]))
        assert cost == expected
        assert total == expected

    def test_skills_dir_isolates_the_listing_budget(self, tmp_path, capsys):
        """--skills-dir 必须同时隔离描述预算统计。

        回归用例。预算统计早先写死全局 SKILLS_DIR，于是 --skills-dir 只隔离了
        逐技能校验，预算却仍去读真实仓库——要么量错目录，要么在临时目录里
        直接抛 FileNotFoundError。
        """
        _good_skill(tmp_path, "good-skill")

        exit_code = validate_main(["--skills-dir", str(tmp_path)])
        out = capsys.readouterr().out

        # 临时目录里只有一个极短描述的技能，预算远低于软上限，因此不应出现
        # 任何预算告警；若预算仍从真实仓库统计，就会把仓库的告警带进来。
        assert exit_code == 0, out
        assert "listing-budget" not in out
        assert "listing-entry-too-long" not in out

    def test_name_mismatch_detected(self, tmp_path):
        skill_dir = _good_skill(tmp_path)
        text = (skill_dir / "SKILL.md").read_text(encoding="utf-8")
        text = text.replace("name: good-skill", "name: other-name")
        (skill_dir / "SKILL.md").write_text(text, encoding="utf-8")
        result = validate_skill(skill_dir)
        assert not result.ok
        assert any(i.code == "name-mismatch" for i in result.errors)

    def test_second_person_description_rejected(self, tmp_path):
        skill_dir = _good_skill(tmp_path)
        text = (skill_dir / "SKILL.md").read_text(encoding="utf-8")
        text = text.replace(
            "This skill should be used when a user needs to analyse bioinformatics data with reproducible pipelines and validated scientific methods.",
            "Use this skill when you need to analyse bioinformatics data with reproducible pipelines and validated scientific methods.",
        )
        (skill_dir / "SKILL.md").write_text(text, encoding="utf-8")
        result = validate_skill(skill_dir)
        assert not result.ok
        assert any(i.code == "desc-second-person" for i in result.errors)

    def test_missing_section_detected(self, tmp_path):
        skill_dir = _good_skill(tmp_path)
        text = (skill_dir / "SKILL.md").read_text(encoding="utf-8")
        text = text.replace("## Validation\nCheck outputs.\n", "")
        (skill_dir / "SKILL.md").write_text(text, encoding="utf-8")
        result = validate_skill(skill_dir)
        assert not result.ok
        assert any(i.code == "missing-section" for i in result.errors)

    def test_hardcoded_path_detected(self, tmp_path):
        skill_dir = _good_skill(tmp_path)
        script = skill_dir / "scripts" / "run.py"
        script.write_text(
            'BASE = "/Users/jung/Desktop/trae/tool/data"\n'
            "import argparse\n"
            "def main(a):\n    print(BASE)\n"
            'if __name__ == "__main__":\n    main(None)\n',
            encoding="utf-8",
        )
        result = validate_skill(skill_dir)
        assert not result.ok
        assert any(i.code == "script-hardcoded-path" for i in result.errors)

    def test_syntax_error_detected(self, tmp_path):
        skill_dir = _good_skill(tmp_path)
        (skill_dir / "scripts" / "run.py").write_text("def broken(:\n", encoding="utf-8")
        result = validate_skill(skill_dir)
        assert not result.ok
        assert any(i.code == "script-syntax" for i in result.errors)

    def test_missing_main_detected(self, tmp_path):
        skill_dir = _good_skill(tmp_path)
        (skill_dir / "scripts" / "run.py").write_text(
            "import argparse\ndef main(a):\n    pass\n", encoding="utf-8"
        )
        result = validate_skill(skill_dir)
        assert not result.ok
        assert any(i.code == "script-no-main" for i in result.errors)


class TestRealSkills:
    """仓库内真实技能必须通过校验。"""

    def test_all_repo_skills_valid(self):
        from validate_skills import SKILLS_DIR, validate_skill

        skills = [p for p in SKILLS_DIR.iterdir() if p.is_dir() and not p.name.startswith(".")]
        if not skills:
            pytest.skip("no skills present")
        for skill_dir in skills:
            result = validate_skill(skill_dir)
            assert result.ok, f"{skill_dir.name}: {[str(i) for i in result.errors]}"
