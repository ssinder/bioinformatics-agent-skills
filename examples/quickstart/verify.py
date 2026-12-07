#!/usr/bin/env python3
"""校验 quickstart 的实际输出是否与提交的预期值一致。

只依赖标准库。用法::

    python examples/quickstart/verify.py --out <输出目录> \
        --expected examples/quickstart/expected/expected.json

退出码 0 表示全部一致，非零表示至少一项不符。

设计约束：

* **只比较科学数值。** 时间戳、绝对路径、耗时等易变字段不参与比较，否则
  这个校验会变成一个随机失败源，反而让人不再信任它。
* **浮点数用容差。** 同一次运行在同一台机器上通常逐位一致，但跨平台可能
  出现末位差异，因此不做精确相等比较。
* **二级结构依赖 DSSP 实现。** 装了外部 DSSP 时，技能会改用外部实现，
  螺旋/折叠/卷曲的统计可能与内置实现不同。此时跳过这几项并给出提示，
  而不是报一个其实是环境差异的失败。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Optional


def _get(data: Any, path: str) -> Any:
    """按点号路径取值，支持列表下标，例如 structures[0].structure.n_chains。"""
    current = data
    for part in path.split("."):
        name, _, index = part.partition("[")
        if name:
            if not isinstance(current, dict) or name not in current:
                raise KeyError(path)
            current = current[name]
        if index:
            position = int(index.rstrip("]"))
            if not isinstance(current, list) or position >= len(current):
                raise KeyError(path)
            current = current[position]
    return current


def _equal(observed: Any, expected: Any, tolerance: float) -> bool:
    if isinstance(expected, bool) or isinstance(observed, bool):
        return observed == expected
    if isinstance(expected, (int, float)) and isinstance(observed, (int, float)):
        return abs(float(observed) - float(expected)) <= tolerance
    if isinstance(expected, dict):
        if not isinstance(observed, dict):
            return False
        return all(
            key in observed and _equal(observed[key], value, tolerance)
            for key, value in expected.items()
        )
    return observed == expected


def main(argv: Optional[list] = None) -> int:
    parser = argparse.ArgumentParser(description="校验 quickstart 输出")
    parser.add_argument("--out", required=True, help="run.sh 的输出目录")
    parser.add_argument("--expected", required=True, help="预期值 JSON")
    args = parser.parse_args(argv)

    expected = json.loads(Path(args.expected).read_text(encoding="utf-8"))
    tolerance = float(expected.get("float_tolerance", 1e-6))
    out = Path(args.out)

    targets = {
        "protein_structure": out / "protein_structure" / "structure_analysis.json",
        "contacts": out / "contacts" / "contacts.json",
    }

    failures = 0
    checked = 0
    skipped = 0

    for section, path in targets.items():
        print("")
        print(f"[{section}] {path.name}")
        if not path.is_file():
            print(f"  FAIL 缺少输出文件: {path}")
            failures += 1
            continue

        data = json.loads(path.read_text(encoding="utf-8"))

        dssp_method = None
        if section == "protein_structure":
            try:
                dssp_method = _get(data, "structures[0].dssp_method")
            except KeyError:
                dssp_method = None

        for key, want in expected[section].items():
            if (
                dssp_method not in (None, "builtin-dssp")
                and ".ss_statistics." in key
            ):
                print(
                    f"  skip {key}: 二级结构由 {dssp_method} 计算，"
                    "与内置实现不可直接比较"
                )
                skipped += 1
                continue

            checked += 1
            try:
                got = _get(data, key)
            except KeyError:
                print(f"  FAIL {key}: 输出里没有这个字段")
                failures += 1
                continue

            if _equal(got, want, tolerance):
                print(f"  ok   {key} = {got}")
            else:
                print(f"  FAIL {key}: 期望 {want}，实际 {got}")
                failures += 1

    print("")
    print(f"校验 {checked} 项，失败 {failures} 项，跳过 {skipped} 项")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
