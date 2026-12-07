#!/usr/bin/env bash
#
# 五分钟首次体验：一条命令，标准库即可，产出真实结果并逐项校验。
#
#   bash examples/quickstart/run.sh              # 输出到临时目录
#   bash examples/quickstart/run.sh /tmp/demo    # 输出到指定目录
#
# 不需要安装任何依赖，不需要网络。两个演示技能的核心算法都是纯 Python 实现。
#
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)"
INPUTS="$SCRIPT_DIR/inputs"
OUT="${1:-$(mktemp -d)}"

mkdir -p "$OUT"
# 保留调用方已有的 PYTHONPATH：既尊重用户环境，也让"屏蔽科学计算栈"的验收
# 可以通过 PYTHONPATH 注入 sitecustomize 拦截器来验证本脚本确实不依赖它们。
export PYTHONPATH="$REPO_ROOT/packages${PYTHONPATH:+:$PYTHONPATH}"

echo "仓库: $REPO_ROOT"
echo "输出: $OUT"

echo ""
echo "== 1/2 protein-structure：8 残基理想 α 螺旋 =="
echo "   预期：1 条链 / 8 残基 / 47 原子，内置 DSSP 判定 100% 螺旋"
python3 "$REPO_ROOT/skills/protein-structure/scripts/analyze_structure.py" \
    --input "$INPUTS/alpha_helix.pdb" \
    --output "$OUT/protein_structure"

echo ""
echo "== 2/2 pymol-structure-visualization：双链复合物界面 =="
echo "   预期：界面刻意布置的 1 个盐桥 + 1 个 π-π 堆积被自动分类出来"
python3 "$REPO_ROOT/skills/pymol-structure-visualization/scripts/analyze_contacts.py" \
    --input "$INPUTS/two_chain_complex.pdb" \
    --output "$OUT/contacts"

echo ""
echo "== 校验实际输出与提交的预期值 =="
python3 "$SCRIPT_DIR/verify.py" \
    --out "$OUT" \
    --expected "$SCRIPT_DIR/expected/expected.json"

echo ""
echo "完成。结果在 $OUT"
echo "下一步：把 examples/README.md 里的技能换成你自己的数据。"
