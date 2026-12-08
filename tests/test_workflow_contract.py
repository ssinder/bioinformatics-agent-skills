"""CI workflow 的自检。

背景：GitHub Actions 把 GITHUB_OUTPUT 当作**文件命令**解析。多行值必须写成
heredoc 形式：

    echo "key<<EOF" >> "$GITHUB_OUTPUT"
    echo "value" >> "$GITHUB_OUTPUT"
    echo "EOF" >> "$GITHUB_OUTPUT"   # <- 这一行不能少

少写结束标记的后果不是「截断」，而是整个 step 直接失败：

    ##[error]Unable to process file command output successfully.
    ##[error]Invalid value. Matching delimiter not found EOF

仓库里的 pr-skill-scan.yml 就踩过这个坑——它用 echo "skills<<EOF" 开头却从未
写出 EOF，于是**每一次触及 skills/ 的 PR 都会红**。这类失败与被测代码无关，
却会挡住所有技能改动，所以单独用一条测试守住。
"""

from __future__ import annotations

import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
WORKFLOWS = REPO_ROOT / ".github" / "workflows"

#: GitHub 的多行 output 语法：<<DELIMITER ... DELIMITER
_HEREDOC = re.compile(r"<<\s*([A-Za-z_][A-Za-z0-9_]*)")


class TestWorkflowOutputFiles:
    """写 GITHUB_OUTPUT 的方式必须能被 GitHub 解析。"""

    def test_every_multiline_output_has_a_terminator(self) -> None:
        """每处多行 output 都必须写出结束标记。"""
        offenders: list[str] = []
        for workflow in sorted(WORKFLOWS.glob("*.y*ml")):
            lines = workflow.read_text(encoding="utf-8").splitlines()
            for index, line in enumerate(lines):
                if "GITHUB_OUTPUT" not in line:
                    continue
                match = _HEREDOC.search(line)
                if not match:
                    continue
                delimiter = match.group(1)
                closed = any(item.strip() == delimiter for item in lines[index + 1:])
                if not closed:
                    offenders.append(
                        f"{workflow.relative_to(REPO_ROOT)}:{index + 1} 缺少结束标记 {delimiter}"
                    )
        assert not offenders, (
            "以下位置写了多行 output 却没写结束标记，GitHub 会直接判失败：\n"
            + "\n".join(offenders)
        )

    def test_workflows_are_parseable_yaml(self) -> None:
        """所有 workflow 都必须是合法 YAML，并且定义了 jobs。"""
        import yaml

        for workflow in sorted(WORKFLOWS.glob("*.y*ml")):
            data = yaml.safe_load(workflow.read_text(encoding="utf-8"))
            assert isinstance(data, dict), f"{workflow.name} 不是合法 workflow"
            assert "jobs" in data, f"{workflow.name} 缺少 jobs"
