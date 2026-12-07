#!/usr/bin/env python3
"""生成 examples/quickstart/inputs/ 下的演示输入。

这些输入是**合成的理想化几何**，不是实验测得的结构：

- ``alpha_helix.pdb``      —— 8 残基理想 α 螺旋（φ=-57°, ψ=-47°, ω=180°）
- ``two_chain_complex.pdb`` —— 两条 3 残基理想 α 螺旋，界面处刻意安排
                              一个盐桥/氢键对与一个 π-π 堆积对

构造手法沿用仓库既有的约定（见 ``tests/make_contact_pdb_fixtures.py``）：
标准氨基酸采用理想坐标模板，接触原子之间的距离由平移精确控制。

用法::

    python examples/quickstart/tools/make_demo_inputs.py
"""

from __future__ import annotations

import math
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
INPUT_DIR = REPO_ROOT / "examples" / "quickstart" / "inputs"


# ---------------------------------------------------------------- 几何工具

def _sub(a, b):
    return [a[i] - b[i] for i in range(3)]

def _dot(a, b):
    return sum(a[i] * b[i] for i in range(3))

def _cross(a, b):
    return [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]]

def _norm(a):
    n = math.sqrt(_dot(a, a))
    return [a[i] / n for i in range(3)]

def _dist(a, b):
    return math.dist(a, b)

def _angle(p, q, r):
    """三点夹角 p-q-r（度）。"""
    u = _norm(_sub(p, q))
    v = _norm(_sub(r, q))
    return math.degrees(math.acos(max(-1.0, min(1.0, _dot(u, v)))))

def _place_atom(a, b, c, bond, angle_deg, torsion_deg):
    """按内坐标放置第四个原子。

    参数含义：
        angle_deg   = 夹角 b-c-d（度）
        torsion_deg = 二面角 a-b-c-d（度，IUPAC 约定：α 螺旋 φ 为负）
    """
    ang = math.radians(180.0 - angle_deg)
    tor = math.radians(-torsion_deg)
    bc = _norm(_sub(b, c))
    n = _norm(_cross(_sub(b, a), bc))
    m = _cross(n, bc)
    d = [
        -bond * math.cos(ang),
        bond * math.sin(ang) * math.cos(tor),
        bond * math.sin(ang) * math.sin(tor),
    ]
    return [c[i] + d[0] * bc[i] + d[1] * m[i] + d[2] * n[i] for i in range(3)]

def _rigid_transform(moving, fixed):
    """返回一个变换函数：把 ``moving`` 坐标系里的点映射到 ``fixed`` 坐标系。

    做法：分别为两组三点构造右手正交基（e1, e2, e3 = e1 x e2），
    再令 R = F * M^T。两个基都是右手系，因此 R 的行列式为 +1 ——
    不会把手性翻转成对映异构体。
    """
    def _frame(points):
        e1 = _norm(_sub(points[1], points[0]))
        v2 = _sub(points[2], points[0])
        v2 = _norm([v2[i] - _dot(v2, e1) * e1[i] for i in range(3)])
        e3 = _norm(_cross(e1, v2))
        return [e1, v2, e3]

    m_frame = _frame(moving)
    f_frame = _frame(fixed)
    m_centroid = [sum(p[i] for p in moving) / 3.0 for i in range(3)]
    f_centroid = [sum(p[i] for p in fixed) / 3.0 for i in range(3)]

    def transform(point):
        local = [point[i] - m_centroid[i] for i in range(3)]
        local_coords = [
            sum(m_frame[a][i] * local[i] for i in range(3)) for a in range(3)
        ]
        world = [
            sum(f_frame[a][i] * local_coords[a] for a in range(3)) for i in range(3)
        ]
        return [world[i] + f_centroid[i] for i in range(3)]

    return transform


# ---------------------------------------------------------------- 理想残基模板
# 标准氨基酸理想坐标：N 在原点，骨架 N/CA/C/O 共面，侧链沿 +z 方向生长。
# 与仓库既有夹具生成器（tests/make_contact_pdb_fixtures.py）采用同一套坐标。

ALA_LOCAL = {
    "N": (0.000, 0.000, 0.000), "CA": (1.458, 0.000, 0.000),
    "C": (2.009, 1.420, 0.000), "O": (1.251, 2.390, 0.000),
    "CB": (2.009, -0.518, 1.426),
}

LEU_LOCAL = {
    "N": (0.000, 0.000, 0.000), "CA": (1.458, 0.000, 0.000),
    "C": (2.009, 1.420, 0.000), "O": (1.251, 2.390, 0.000),
    "CB": (2.009, -0.518, 1.426), "CG": (3.478, -0.341, 1.685),
    "CD1": (3.510, -1.293, 2.774), "CD2": (4.516, 0.276, 2.072),
}

GLU_LOCAL = {
    "N": (0.000, 0.000, 0.000), "CA": (1.458, 0.000, 0.000),
    "C": (2.009, 1.420, 0.000), "O": (1.251, 2.390, 0.000),
    "CB": (2.009, -0.518, 1.426), "CG": (3.478, -0.341, 1.685),
    "CD": (3.877, 1.093, 2.160), "OE1": (3.541, 2.379, 2.834),
    "OE2": (5.029, 0.881, 2.774),
}

LYS_LOCAL = {
    "N": (0.000, 0.000, 0.000), "CA": (1.458, 0.000, 0.000),
    "C": (2.009, 1.420, 0.000), "O": (1.251, 2.390, 0.000),
    "CB": (2.009, -0.518, 1.426), "CG": (3.478, -0.341, 1.685),
    "CD": (3.877, 1.093, 2.160), "CE": (4.346, 0.824, 3.221),
    "NZ": (3.627, 1.733, 4.061),
}

PHE_LOCAL = {
    "N": (0.000, 0.000, 0.000), "CA": (1.458, 0.000, 0.000),
    "C": (2.009, 1.420, 0.000), "O": (1.251, 2.390, 0.000),
    "CB": (2.009, -0.518, 1.426), "CG": (3.478, -0.341, 1.685),
    "CD1": (3.633, -1.362, 2.372), "CD2": (4.516, 0.341, 1.860),
    "CE1": (4.716, -1.850, 3.416), "CE2": (5.599, 0.871, 2.904),
    "CZ": (5.682, -0.162, 4.460),
}

RESIDUE_TEMPLATES = {
    "ALA": ALA_LOCAL, "LEU": LEU_LOCAL, "GLU": GLU_LOCAL,
    "LYS": LYS_LOCAL, "PHE": PHE_LOCAL,
}


# ---------------------------------------------------------------- 螺旋构造

PHI, PSI, OMEGA = -57.0, -47.0, 180.0   # 理想 α 螺旋
B_N_CA, B_CA_C, B_C_N = 1.458, 1.525, 1.329
A_N_CA_C, A_CA_C_N, A_C_N_CA = 111.2, 116.2, 121.7
B_C_O, A_CA_C_O = 1.231, 120.8

# CB 的几何（与理想残基模板一致）
CB_LEN, CB_ANG, CB_TOR = 1.614, 100.12, -116.18


def _build_helix(res_names):
    """按理想 α 螺旋内坐标构造一条肽链，返回每个残基的原子坐标字典。"""
    residues = []
    n, ca, c = [0.0, 0.0, 0.0], [1.458, 0.0, 0.0], [2.009, 1.420, 0.0]
    residues.append({"N": n, "CA": ca, "C": c})
    for _ in range(1, len(res_names)):
        pn, pca, pc = residues[-1]["N"], residues[-1]["CA"], residues[-1]["C"]
        nn = _place_atom(pn, pca, pc, B_C_N, A_CA_C_N, PSI)
        nca = _place_atom(pca, pc, nn, B_N_CA, A_C_N_CA, OMEGA)
        nc = _place_atom(pc, nn, nca, B_CA_C, A_N_CA_C, PHI)
        residues.append({"N": nn, "CA": nca, "C": nc})
    for residue in residues:
        residue["O"] = _place_atom(
            residue["N"], residue["CA"], residue["C"], B_C_O, A_CA_C_O, PSI + 180.0
        )
        residue["CB"] = _place_atom(
            residue["N"], residue["C"], residue["CA"], CB_LEN, CB_ANG, CB_TOR
        )
    return residues


def _attach_side_chain(residue, res_name):
    """把理想侧链刚性贴合到残基的 N/CA/CB 上。

    模板与链上残基的 N/CA/CB 三点距离完全一致，因此存在唯一的纯旋转映射；
    侧链的内部几何（键长、键角、χ1）因而与模板逐位一致。
    """
    template = RESIDUE_TEMPLATES[res_name]
    order = [a for a in template if a not in ("N", "CA", "C", "O")]
    if not order:
        return
    transform = _rigid_transform(
        [[template[a][i] for i in range(3)] for a in ("N", "CA", "CB")],
        [[residue[a][i] for i in range(3)] for a in ("N", "CA", "CB")],
    )
    for name in ("N", "CA", "CB"):
        residue[name] = transform(template[name])
    for name in order:
        residue[name] = transform(template[name])


def _canonicalise(residues):
    """把肽链的螺旋轴对齐到 +z 轴并过原点，便于后续按几何关系摆放两条链。"""
    cas = [r["CA"] for r in residues]
    axis = _norm(_sub(cas[-1], cas[0]))
    # 构造把 axis 旋到 +z 的正交基
    helper = [1.0, 0.0, 0.0] if abs(axis[0]) < 0.9 else [0.0, 1.0, 0.0]
    u = _norm(_cross(axis, helper))
    v = _cross(axis, u)
    centroid = [sum(p[i] for p in cas) / len(cas) for i in range(3)]
    out = []
    for residue in residues:
        new = {}
        for name, xyz in residue.items():
            d = _sub(xyz, centroid)
            new[name] = [
                _dot(d, u), _dot(d, v), _dot(d, axis),
            ]
        out.append(new)
    return out


def _rotate_z(point, degrees):
    rad = math.radians(degrees)
    cos_t, sin_t = math.cos(rad), math.sin(rad)
    return [
        point[0] * cos_t - point[1] * sin_t,
        point[0] * sin_t + point[1] * cos_t,
        point[2],
    ]


def _translate(point, offset):
    return [point[i] + offset[i] for i in range(3)]


# ---------------------------------------------------------------- PDB 输出

def _atom_line(serial, name, res_name, chain, res_seq, xyz, element):
    """按 PDB v3.3 固定列宽生成一行 ATOM 记录。"""
    x, y, z = xyz
    return (
        f"ATOM  {serial:>5} {name:<4} {res_name:>3} {chain:>1}{res_seq:>4}    "
        f"{x:>8.3f}{y:>8.3f}{z:>8.3f}{1.00:>6.2f}{20.00:>6.2f}          {element:>2}"
    )

def _element_of(atom_name):
    name = atom_name.strip()
    if name[:1].isdigit():
        name = name[1:]
    return name[:1].upper()


def _write_pdb(path, header_lines, chains):
    """写出 PDB 文件。``chains`` 为 [(chain_id, res_name, res_seq, atoms)] 列表。"""
    lines = list(header_lines)
    serial = 1
    for chain_id, res_name, res_seq, atoms in chains:
        for atom_name, xyz in atoms:
            lines.append(_atom_line(
                serial, atom_name, res_name, chain_id, res_seq, xyz, _element_of(atom_name)
            ))
            serial += 1
        lines.append("TER")
    lines.append("END")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


# ---------------------------------------------------------------- 演示输入 1：理想 α 螺旋

#: 8 残基理想 α 螺旋。序列刻意挑选，使侧链组成不全是甲基：
#: 一个 LEU（疏水）、一个 GLU（带负电），其余是 ALA。
HELIX_SEQUENCE = ["ALA", "LEU", "ALA", "GLU", "ALA", "ALA", "ALA", "ALA"]

HELIX_HEADER = [
    "HEADER    IDEAL ALPHA HELIX",
    "TITLE     SYNTHETIC IDEAL ALPHA HELIX FOR THE QUICKSTART DEMO",
    "REMARK 900 THIS IS A SYNTHETIC STRUCTURE, NOT AN EXPERIMENTAL COORDINATE FILE.",
    "REMARK 900 BACKBONE BUILT FROM IDEAL INTERNAL COORDINATES:",
    "REMARK 900     PHI=-57.0  PSI=-47.0  OMEGA=180.0  (TEXTBOOK ALPHA HELIX)",
    "REMARK 900 SIDE CHAINS USE THE SAME IDEAL RESIDUE TEMPLATES AS THE REPO FIXTURES.",
    "REMARK 900 REGENERATE WITH: python examples/quickstart/tools/make_demo_inputs.py",
]


def _build_alpha_helix():
    """构造 8 残基理想 α 螺旋，返回 (header, chains)。"""
    residues = _build_helix(HELIX_SEQUENCE)
    for residue, res_name in zip(residues, HELIX_SEQUENCE):
        _attach_side_chain(residue, res_name)
    chains = []
    for index, (residue, res_name) in enumerate(zip(residues, HELIX_SEQUENCE), start=1):
        template = RESIDUE_TEMPLATES[res_name]
        atoms = [(name, residue[name]) for name in template]
        chains.append(("A", res_name, index, atoms))
    return list(HELIX_HEADER), chains


# ---------------------------------------------------------------- 演示输入 2：两链复合物

#: 两条 3 残基理想 α 螺旋。界面处刻意安排两种相互作用：
#:   LYS1(A).NZ  ...  GLU1(B).OE1   ->  盐桥 + 氢键
#:   PHE2(A).CG  ...  PHE3(B).CG   ->  pi-pi 堆积
CHAIN_A = ["LYS", "PHE", "ALA"]
CHAIN_B = ["GLU", "ALA", "PHE"]

#: 目标接触距离（Å）。判定阈值见 contact_chemistry.py：
#: 氢键 <= 3.5、盐桥 <= 4.0、pi-pi <= 5.0、疏水 <= 4.5。
TARGET_SALT = 2.9
TARGET_PI_PI = 4.4

#: 允许的最小跨链原子间距（Å），低于此值视为原子重叠。
MIN_SEPARATION = 2.2

COMPLEX_HEADER = [
    "HEADER    SYNTHETIC TWO CHAIN HELIX HELIX COMPLEX",
    "TITLE     SYNTHETIC DEMO COMPLEX FOR THE QUICKSTART DEMO",
    "REMARK 900 THIS IS A SYNTHETIC STRUCTURE, NOT AN EXPERIMENTAL COORDINATE FILE.",
    "REMARK 900 BOTH CHAINS ARE IDEAL ALPHA HELICES (PHI=-57.0 PSI=-47.0 OMEGA=180.0).",
    "REMARK 900 CHAIN B IS PLACED BY A DETERMINISTIC SEARCH SO THAT:",
    "REMARK 900     LYS1(A).NZ  ... GLU1(B).OE1  SALT BRIDGE / HYDROGEN BOND",
    "REMARK 900     PHE2(A).CG  ... PHE3(B).CG  PI-PI STACKING",
    "REMARK 900 REGENERATE WITH: python examples/quickstart/tools/make_demo_inputs.py",
]


def _place_chain_b(chain_b, theta, offset):
    """把 B 链绕 z 轴旋转 theta 度、再平移 offset 后返回新坐标。"""
    out = []
    for residue in chain_b:
        new = {}
        for name, xyz in residue.items():
            new[name] = _translate(_rotate_z(xyz, theta), offset)
        out.append(new)
    return out


def _residue_min_distance(residues_a, residues_b, name_a, name_b):
    """两条链里指定原子名之间的最小间距（用于校验目标接触）。"""
    best = float("inf")
    for ra in residues_a:
        for rb in residues_b:
            if name_a not in ra or name_b not in rb:
                continue
            for xa in ra.values():
                for xb in rb.values():
                    best = min(best, _dist(xa, xb))
    return best


def _min_cross_separation(residues_a, residues_b, skip_pairs):
    """两条链之间的最小原子间距，跳过刻意设计的接触对。"""
    best = float("inf")
    for i, ra in enumerate(residues_a):
        for j, rb in enumerate(residues_b):
            if (i, j) in skip_pairs:
                continue
            for xa in ra.values():
                for xb in rb.values():
                    best = min(best, _dist(xa, xb))
    return best


def _search_interface(chain_a, chain_b):
    """确定性网格搜索：找到同时满足两个接触距离的摆放。"""
    best = None
    thetas = [t * 5.0 for t in range(72)]
    offsets = [
        (dx, dy, dz)
        for dx in [6.0 + 0.5 * k for k in range(15)]
        for dy in [-2.0 + 0.5 * k for k in range(9)]
        for dz in [-4.0 + 0.5 * k for k in range(17)]
    ]
    for theta in thetas:
        for offset in offsets:
            moved = _place_chain_b(chain_b, theta, offset)
            d_salt = _residue_min_distance(chain_a, moved, "NZ", "OE1")
            d_pi = _residue_min_distance(chain_a, moved, "CG", "CG")
            cost = (d_salt - TARGET_SALT) ** 2 + (d_pi - TARGET_PI_PI) ** 2
            if best is None or cost < best["cost"]:
                best = {
                    "cost": cost, "theta": theta, "offset": offset,
                    "d_salt": d_salt, "d_pi": d_pi, "moved": moved,
                }
    if best is None:
        raise SystemExit("界面搜索失败")
    return best


def _build_two_chain_complex():
    """构造两链复合物，返回 (header, chains)。"""
    residues_a = _canonicalise(_build_helix(CHAIN_A))
    residues_b = _canonicalise(_build_helix(CHAIN_B))
    for residue, res_name in zip(residues_a, CHAIN_A):
        _attach_side_chain(residue, res_name)
    for residue, res_name in zip(residues_b, CHAIN_B):
        _attach_side_chain(residue, res_name)

    best = _search_interface(residues_a, residues_b)
    moved = best["moved"]
    separation = _min_cross_separation(residues_a, moved, {(0, 0), (1, 2)})
    if separation < MIN_SEPARATION:
        raise SystemExit(
            "界面搜索结果存在原子重叠：最小跨链间距 %.2f Å" % separation
        )

    chains = []
    for index, (residue, res_name) in enumerate(zip(residues_a, CHAIN_A), start=1):
        template = RESIDUE_TEMPLATES[res_name]
        chains.append(("A", res_name, index, [(n, residue[n]) for n in template]))
    for index, (residue, res_name) in enumerate(zip(moved, CHAIN_B), start=1):
        template = RESIDUE_TEMPLATES[res_name]
        chains.append(("B", res_name, index, [(n, residue[n]) for n in template]))

    header = list(COMPLEX_HEADER)
    header.append(
        "REMARK 900 MEASURED CONTACTS: SALT=%.2f A  PI-PI=%.2f A  MIN_SEP=%.2f A"
        % (best["d_salt"], best["d_pi"], separation)
    )
    return header, chains


# ---------------------------------------------------------------- 自检

def _self_check(chains):
    """验证生成的坐标没有明显问题（原子重叠）。"""
    problems = []
    residues = []
    for chain_id, res_name, res_seq, atoms in chains:
        coords = [xyz for _, xyz in atoms]
        for i in range(len(coords)):
            for j in range(i + 1, len(coords)):
                d = _dist(coords[i], coords[j])
                if d < 0.9:
                    problems.append(
                        "%s:%s%d 残基内原子间距过小 %.3f Å"
                        % (chain_id, res_name, res_seq, d)
                    )
        residues.append((chain_id, res_name, res_seq, coords))
    for i in range(len(residues)):
        for j in range(i + 1, len(residues)):
            if residues[i][0] == residues[j][0]:
                continue
            for xa in residues[i][3]:
                for xb in residues[j][3]:
                    d = _dist(xa, xb)
                    if d < 0.9:
                        problems.append(
                            "%s%s%s 与 %s%s%s 原子重叠 %.3f Å"
                            % (residues[i][0], residues[i][1], residues[i][2],
                               residues[j][0], residues[j][1], residues[j][2], d)
                        )
    if problems:
        raise SystemExit("输入自检失败:\n  " + "\n  ".join(problems[:10]))


# ---------------------------------------------------------------- 主入口

def main() -> int:
    """写出全部演示输入。"""
    INPUT_DIR.mkdir(parents=True, exist_ok=True)

    header, chains = _build_alpha_helix()
    _self_check(chains)
    path = _write_pdb(INPUT_DIR / "alpha_helix.pdb", header, chains)
    print("已写出 %s" % path.relative_to(REPO_ROOT))

    header, chains = _build_two_chain_complex()
    _self_check(chains)
    path = _write_pdb(INPUT_DIR / "two_chain_complex.pdb", header, chains)
    print("已写出 %s" % path.relative_to(REPO_ROOT))

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
