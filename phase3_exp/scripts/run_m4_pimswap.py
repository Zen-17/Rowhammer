#!/usr/bin/env python3
"""Unified cycle-accurate M4 campaign runner: Bank-Local PIM-Swap (ReLoop-PIM) vs MC (ReLoop-MC).

Writes exclusively under phase3_exp/runs/M4_pimswap/ and phase3_exp/results/m4_pimswap/,
leaving m3/, m3_clean/, pim-phase1/, and pim-phase2/ completely untouched.

Modules:
  1. benign      - Real-14.5K + scaling + HBM3 x32 sustained benign overhead & energy
  2. a5_focus    - P0-1 boundary-coupling + rot_xor defense vs A5 (1/16 scale, N=100..300)
  3. hbm3_ecc    - 4-tier HBM2/HBM3 ECC semantics across A1/A3/A5 (1/16 scale)
  4. sub1k       - Future sub-1K scaling (1/16 scale, W2 & DEC x A1/A3/A4, N=100..300)
  5. real100     - Real-14.5K closed-loop attacks (DEC x A1..A5, N=50..100)
  6. ablations   - 8-scheme design ablation matrix (DEC x A1/A3/A5, 1/16 scale, N=100)
  7. sensitivity - Geometry, detect-window & epilogue-scrub sensitivity sweeps (DEC, 1/16 scale, N=50)
  8. e2_faithful - Full-horizon faithful Monte Carlo sweep (swap_acts=8, 200 trials)
  9. smoke       - UnitMechanisms (13 tests) + BasicClosedLoopSmoke + quick harness check
 10. all         - benign + a5_focus + hbm3_ecc + sub1k + real100 + ablations + sensitivity + e2_faithful + summarize
"""
from __future__ import annotations

import csv
import json
import os
import subprocess
import sys
import zlib
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from phase3_exp.harness.classify import classify
from phase3_exp.harness.stats import wilson, zero_escape_upper

EXP = ROOT / "phase3_exp"
SIM = EXP / "build/simulator/sim"
DEVICE_HBM2 = ROOT / "pim-phase1/simulator/ini/HBM2_samsung_2M_16B_x64.ini"
SYSTEM = EXP / "configs/system_1ch_quiet.ini"
DEVICE_HBM3_X32 = EXP / "configs/hbm3_x32.ini"
SYSTEM_HBM3_X32 = EXP / "configs/system_1ch_hbm3_x32.ini"
RESULTS = EXP / "results/m4_pimswap"
RUNS = EXP / "runs/M4_pimswap"
SIM_BASE = 20261122
SCHEMA_VERSION = "m4_p0_v2"
HC_FIRST_MIN = 14531.0
PARA_P_14K = 0.01171875
SCALE_SUB1K = 1.0 / 16.0
QUICK = os.environ.get("M4_QUICK", "0") == "1"


def _default_workers() -> int:
    host_cpus = os.cpu_count() or 8
    quota_cpus = host_cpus
    v1_quota = Path("/sys/fs/cgroup/cpu/cpu.cfs_quota_us")
    v1_period = Path("/sys/fs/cgroup/cpu/cpu.cfs_period_us")
    v2_max = Path("/sys/fs/cgroup/cpu.max")
    try:
        if v1_quota.is_file() and v1_period.is_file():
            q = int(v1_quota.read_text().strip())
            p = int(v1_period.read_text().strip())
            if q > 0 and p > 0:
                quota_cpus = max(1, q // p)
        elif v2_max.is_file():
            parts = v2_max.read_text().strip().split()
            if len(parts) == 2 and parts[0] != "max" and int(parts[1]) > 0:
                quota_cpus = max(1, int(parts[0]) // int(parts[1]))
    except (OSError, ValueError):
        pass
    eff_cpus = min(host_cpus, quota_cpus)
    return min(96, max(4, eff_cpus - 8))


WORKERS = int(os.environ.get("M4_WORKERS", str(_default_workers())))

# [LIT] HBM2 / Aquabolt-XL unit energy parameters (O'Connor MICRO'17; Lee ISCA'21)
E_ACT_PRE_NJ = 1.30
E_BANK_GRF_PJ_PER_BIT = 0.85
E_TSV_DQ_CONSERVATIVE_PJ_PER_BIT = 3.90
E_TSV_DQ_TYPICAL_PJ_PER_BIT = 7.00

RAW_FIELDS = [
    "schema_version", "kind", "label", "device_arch", "workload", "scheme", "swap_mode", "attack",
    "ecc_mode", "mapping_mode", "boundary_coupling", "access_mode", "repeats",
    "scale", "hc_target", "mg_k", "region_n", "detect_window", "index", "seed", "status", "outcome",
    "flips", "latent_flips", "cycles", "pim_items", "useful_pim_items", "replay_pim_items",
    "effective_throughput", "swap_cycles", "swap_count", "swap_ab_acts", "swap_bank_acts",
    "swap_dq_bytes", "swap_bank_grf_bytes", "para_cycles", "para_commands",
    "para_sb_commands", "para_ab_commands", "reg_ref_count", "reg_ref_cycles", "reg_ref_bank_acts",
    "epilogue_scrub_rows", "epilogue_scrub_cycles", "replay_attempts", "nested_faults",
    "ecs_alerts", "ondie_sec_miscorrects", "l2_exhausted",
    "total_bank_acts", "c_effective", "r0", "r1",
    "swap_act_energy_nj", "swap_data_energy_cons_nj", "swap_data_energy_typ_nj",
    "para_energy_nj", "reg_ref_energy_nj", "mitigation_energy_cons_nj", "mitigation_energy_typ_nj",
    "bit_exact", "replayed", "withheld", "recovery_failed", "misrecovered", "error",
]


def grid_seed(grid: str, index: int) -> int:
    mixed = (SIM_BASE + zlib.crc32(grid.encode("utf-8")) + index) % (2**31)
    return int(mixed)


def compute_energy_nj(raw: dict) -> dict:
    """Compute per-run swap, PARA, and REG_REF mitigation energy (nJ) from activity counts."""
    swap_bank_acts = float(raw.get("swap_bank_acts", 0) or 0)
    swap_dq_bytes = float(raw.get("swap_dq_bytes", 0) or 0)
    swap_grf_bytes = float(raw.get("swap_bank_grf_bytes", 0) or 0)
    para_sb = float(raw.get("para_sb_commands", 0) or 0)
    para_ab = float(raw.get("para_ab_commands", 0) or 0)
    reg_ref_bank_acts = float(raw.get("reg_ref_bank_acts", 0) or 0)

    swap_act_nj = swap_bank_acts * E_ACT_PRE_NJ
    swap_data_cons_nj = (
        swap_grf_bytes * 8.0 * E_BANK_GRF_PJ_PER_BIT
        + swap_dq_bytes * 8.0 * E_TSV_DQ_CONSERVATIVE_PJ_PER_BIT
    ) / 1000.0
    swap_data_typ_nj = (
        swap_grf_bytes * 8.0 * E_BANK_GRF_PJ_PER_BIT
        + swap_dq_bytes * 8.0 * E_TSV_DQ_TYPICAL_PJ_PER_BIT
    ) / 1000.0
    para_nj = (para_sb * 2.0 + para_ab * 16.0) * E_ACT_PRE_NJ
    reg_ref_nj = reg_ref_bank_acts * E_ACT_PRE_NJ
    return {
        "swap_act_energy_nj": swap_act_nj,
        "swap_data_energy_cons_nj": swap_data_cons_nj,
        "swap_data_energy_typ_nj": swap_data_typ_nj,
        "para_energy_nj": para_nj,
        "reg_ref_energy_nj": reg_ref_nj,
        "mitigation_energy_cons_nj": swap_act_nj + swap_data_cons_nj + para_nj + reg_ref_nj,
        "mitigation_energy_typ_nj": swap_act_nj + swap_data_typ_nj + para_nj + reg_ref_nj,
    }


def make_spec(
    kind: str,
    label: str,
    workload: str,
    scheme: str,
    swap_mode: str,
    attack: str,
    scale: float,
    index: int,
    *,
    access_mode: str = "reuse",
    repeats: int = 1,
    hc_target: float | None = None,
    ecc_mode: str = "HBM2_SECDED",
    mapping_mode: str = "rot_xor",
    boundary_coupling: bool | None = None,
    device_arch: str = "HBM2_x64",
    mg_k: int = 31,
    region_n: int = 64,
    detect_window: int = 1024,
    disable_gate: bool = False,
    disable_epilogue_scrub: bool = False,
    folder_tag: str = "",
) -> dict:
    hc_val = HC_FIRST_MIN * scale if hc_target is None else float(hc_target)
    hc_tag = int(round(hc_val))
    eff_bc = (scheme == "OURS" or scheme.startswith("OURS-")) if boundary_coupling is None else bool(boundary_coupling)
    bc_tag = "bc1" if eff_bc else "bc0"
    gate_tag = "g0" if disable_gate else "g1"
    epi_tag = "epi0" if disable_epilogue_scrub else "epi1"
    geom_grid = f"k{mg_k}|n{region_n}|ed{detect_window}|{gate_tag}|{epi_tag}"
    if folder_tag:
        geom_grid = f"{geom_grid}|{folder_tag}"
    grid = (
        f"{kind}|{workload}|{attack}|{scale:.6f}|{access_mode}|r{repeats}"
        f"|{device_arch}|{ecc_mode}|{mapping_mode}|{bc_tag}|{geom_grid}"
    )
    para_p = PARA_P_14K if scheme == "PARA" else 0.0
    extra_folder = ""
    if (
        mg_k != 31
        or region_n != 64
        or detect_window != 1024
        or disable_gate
        or disable_epilogue_scrub
        or folder_tag
    ):
        extra_folder = f"_k{mg_k}_n{region_n}_ed{detect_window}_{gate_tag}_{epi_tag}"
        if folder_tag:
            extra_folder = f"{extra_folder}_{folder_tag}"
    folder = (
        f"{label}_{workload}_{attack}_{access_mode}_r{repeats}_h{hc_tag}"
        f"_{device_arch}_{ecc_mode}_{mapping_mode}_{bc_tag}{extra_folder}_{index}"
    )
    return {
        "kind": kind,
        "label": label,
        "device_arch": device_arch,
        "workload": workload,
        "scheme": scheme,
        "swap_mode": swap_mode,
        "attack": attack,
        "ecc_mode": ecc_mode,
        "mapping_mode": mapping_mode,
        "boundary_coupling": eff_bc,
        "access_mode": access_mode,
        "repeats": repeats,
        "scale": scale,
        "hc_target": hc_val,
        "mg_k": int(mg_k),
        "region_n": int(region_n),
        "detect_window": int(detect_window),
        "disable_gate": bool(disable_gate),
        "disable_epilogue_scrub": bool(disable_epilogue_scrub),
        "index": index,
        "para_p": para_p,
        "seed": grid_seed(grid, index),
        "out": str(RUNS / kind / folder),
    }


def benign_specs() -> list:
    rows = []
    # Module 1A: Sustained real-14.5K benign overhead across workloads & access modes (N=5)
    variants = [
        ("NONE", "NONE", "mc"),
        ("REG_REF", "REG_REF", "mc"),
        ("PARA", "PARA", "mc"),
        ("FIX-MC", "FIX", "mc"),
        ("ADA-MC", "ADA", "mc"),
        ("ADA-PIM", "ADA", "pim"),
        ("ReLoop-MC", "OURS", "mc"),
        ("ReLoop-PIM", "OURS", "pim"),
    ]
    n_rep = 1 if QUICK else 5
    matrix_1a = [
        ("W2", "streaming", 4),
        ("W2", "reuse", 4),
        ("GEMV", "streaming", 8),
        ("GEMV", "reuse", 8),
        ("DEC", "streaming", 4),
        ("DEC", "reuse", 4),
        ("W4", "reuse", 1),
    ]
    for workload, access_mode, repeats in matrix_1a:
        for label, scheme, swap_mode in variants:
            for idx in range(n_rep):
                rows.append(
                    make_spec(
                        "benign_14k", label, workload, scheme, swap_mode, "NO_ATK", 1.0, idx,
                        access_mode=access_mode, repeats=repeats, hc_target=HC_FIRST_MIN,
                    )
                )

    # Module 1B: Benign threshold-scaling sweep down to sub-1K (N=3)
    scale_variants = [
        ("NONE", "NONE", "mc"),
        ("REG_REF", "REG_REF", "mc"),
        ("PARA", "PARA", "mc"),
        ("FIX-MC", "FIX", "mc"),
        ("ADA-MC", "ADA", "mc"),
        ("ReLoop-MC", "OURS", "mc"),
        ("ReLoop-PIM", "OURS", "pim"),
    ]
    n_scale = 1 if QUICK else 3
    for hc in (14531, 8000, 4000, 2000, 1000, 908):
        scale = min(1.0, float(hc) / HC_FIRST_MIN)
        for workload, repeats in (("W2", 4), ("DEC", 4)):
            for label, scheme, swap_mode in scale_variants:
                for idx in range(n_scale):
                    rows.append(
                        make_spec(
                            "benign_scale", label, workload, scheme, swap_mode, "NO_ATK", scale, idx,
                            access_mode="reuse", repeats=repeats, hc_target=float(hc),
                        )
                    )

    # Module 1C: HBM3 32-bit Pseudo-Channel bandwidth pressure (BL=8, 32B/burst, 1/2 external BW)
    x32_variants = [
        ("NONE", "NONE", "mc"),
        ("REG_REF", "REG_REF", "mc"),
        ("ReLoop-MC", "OURS", "mc"),
        ("ReLoop-PIM", "OURS", "pim"),
    ]
    n_x32 = 1 if QUICK else 5
    for workload, access_mode, repeats in (("DEC", "reuse", 4), ("W2", "reuse", 4), ("GEMV", "streaming", 8)):
        for label, scheme, swap_mode in x32_variants:
            for idx in range(n_x32):
                rows.append(
                    make_spec(
                        "benign_hbm3_x32", label, workload, scheme, swap_mode, "NO_ATK", 1.0, idx,
                        access_mode=access_mode, repeats=repeats, hc_target=HC_FIRST_MIN,
                        ecc_mode="HBM3_ECS", mapping_mode="rot_xor",
                        device_arch="HBM3_x32",
                    )
                )
    return rows


def a5_focus_specs() -> list:
    """Module 2: P0-1 boundary-coupling & rot_xor security proof against A5 (1/16 scale)."""
    rows = []
    configs = [
        ("ReLoop-PIM-NoBC", "OURS", "pim", "xor", False, 100),
        ("ReLoop-PIM-BC-XOR", "OURS", "pim", "xor", True, 100),
        ("ReLoop-PIM-BC-RotXOR", "OURS", "pim", "rot_xor", True, 300),
        ("NONE", "NONE", "mc", "xor", False, 100),
    ]
    for workload in ("W2", "DEC"):
        for label, scheme, swap_mode, mapping_mode, bc, count in configs:
            eff_count = 4 if QUICK else count
            for idx in range(eff_count):
                rows.append(
                    make_spec(
                        "a5_focus", label, workload, scheme, swap_mode, "A5", SCALE_SUB1K, idx,
                        access_mode="reuse", repeats=1,
                        ecc_mode="HBM2_SECDED", mapping_mode=mapping_mode, boundary_coupling=bc,
                    )
                )
    return rows


def hbm3_ecc_specs() -> list:
    """Module 3: 4-tier HBM2/HBM3 ECC semantics across A1/A3/A5 (1/16 scale, DEC)."""
    rows = []
    ecc_modes = ("HBM2_SECDED", "HBM3_SILENT_CE", "HBM3_ECS", "HBM3_ONDIE_SEC")
    variants = [
        ("NONE", "NONE", "mc", 50),
        ("PARA", "PARA", "mc", 50),
        ("ReLoop-MC", "OURS", "mc", 50),
        ("ReLoop-PIM", "OURS", "pim", 100),
    ]
    for attack in ("A1", "A3", "A5"):
        for ecc_mode in ecc_modes:
            for label, scheme, swap_mode, count in variants:
                eff_count = 4 if QUICK else count
                for idx in range(eff_count):
                    rows.append(
                        make_spec(
                            "hbm3_ecc", label, "DEC", scheme, swap_mode, attack, SCALE_SUB1K, idx,
                            access_mode="reuse", repeats=1,
                            ecc_mode=ecc_mode, mapping_mode="rot_xor",
                        )
                    )
    return rows


def sub1k_specs() -> list:
    """Module 4: Scaled-up 1/16 technology scaling attack + reference matrix."""
    rows = []
    variants = [
        ("NONE", "NONE", "mc", 100),
        ("REACT-Full", "REACT_B0", "mc", 100),
        ("REACT-Sel", "REACT", "mc", 100),
        ("REG_REF", "REG_REF", "mc", 100),
        ("PARA", "PARA", "mc", 100),
        ("FIX-MC", "FIX", "mc", 100),
        ("ADA-MC", "ADA", "mc", 100),
        ("ReLoop-MC", "OURS", "mc", 100),
        ("ReLoop-PIM", "OURS", "pim", 300),
    ]
    for workload in ("W2", "DEC"):
        for attack in ("A1", "A3", "A4"):
            for label, scheme, swap_mode, count in variants:
                eff_count = 30 if (label == "FIX-MC" and attack == "A3") else count
                if QUICK:
                    eff_count = 4
                for idx in range(eff_count):
                    rows.append(
                        make_spec(
                            "sub1k", label, workload, scheme, swap_mode, attack, SCALE_SUB1K, idx,
                            access_mode="reuse", repeats=1,
                        )
                    )
        ref_count = 2 if QUICK else 5
        for label, scheme, swap_mode, _ in variants:
            for idx in range(ref_count):
                rows.append(
                    make_spec(
                        "sub1k_ref", label, workload, scheme, swap_mode, "NO_ATK", SCALE_SUB1K, idx,
                        access_mode="reuse", repeats=1,
                    )
                )
    return rows


def real100_specs() -> list:
    """Module 5: Real-14.5K high-confidence closed-loop attacks across A1..A5."""
    rows = []
    variants = [
        ("NONE", "NONE", "mc", 50),
        ("REACT-Sel", "REACT", "mc", 50),
        ("FIX-MC", "FIX", "mc", 50),
        ("REG_REF", "REG_REF", "mc", 50),
        ("ReLoop-PIM", "OURS", "pim", 100),
    ]
    for attack in ("A1", "A2", "A3", "A4", "A5"):
        for label, scheme, swap_mode, count in variants:
            eff_count = 4 if QUICK else count
            for idx in range(eff_count):
                rows.append(
                    make_spec(
                        "real100", label, "DEC", scheme, swap_mode, attack, 1.0, idx,
                        access_mode="reuse", repeats=1,
                    )
                )
    return rows


def ablations_specs() -> list:
    """Module 6: 8-scheme design ablation matrix (DEC x A1/A3/A5, 1/16 scale)."""
    rows = []
    schemes = [
        ("ReLoop-PIM", "OURS", "rot_xor", True, False, False),
        ("ReLoop-PIM-noCE", "OURS-CE", "rot_xor", True, False, False),
        ("ReLoop-PIM-noScrub", "OURS-SCRUB", "rot_xor", True, False, True),
        ("ReLoop-PIM-noEpoch", "OURS-EPOCH", "rot_xor", True, False, False),
        ("ReLoop-PIM-G1.5", "OURS-G1.5", "rot_xor", True, False, False),
        ("ReLoop-PIM-noDet", "OURS-DET", "rot_xor", True, False, False),
        ("ReLoop-PIM-NoGate", "OURS-NOGATE", "rot_xor", True, True, False),
        ("Hybrid-Uncoupled", "HYBRID_UNCOUPLED", "xor", False, False, True),
    ]
    n_rep = 2 if QUICK else 100
    for attack in ("A1", "A3", "A5"):
        for label, scheme, mapping_mode, bc, dis_gate, dis_epi in schemes:
            for idx in range(n_rep):
                rows.append(
                    make_spec(
                        "ablations", label, "DEC", scheme, "pim", attack, SCALE_SUB1K, idx,
                        access_mode="reuse", repeats=1,
                        mapping_mode=mapping_mode, boundary_coupling=bc,
                        disable_gate=dis_gate, disable_epilogue_scrub=dis_epi,
                    )
                )
    return rows


def sensitivity_specs() -> list:
    """Module 7: Geometry, detect-window, and epilogue-scrub sensitivity sweeps."""
    rows = []
    n_rep = 2 if QUICK else 50
    for rn in (16, 64, 256):
        for idx in range(n_rep):
            rows.append(
                make_spec(
                    "sensitivity", f"Sens-N{rn}", "DEC", "OURS", "pim", "A3", SCALE_SUB1K, idx,
                    access_mode="reuse", repeats=1,
                    mg_k=31, region_n=rn, detect_window=1024, folder_tag="sweep_rn",
                )
            )
    for mk in (15, 31):
        for idx in range(n_rep):
            rows.append(
                make_spec(
                    "sensitivity", f"Sens-K{mk}", "DEC", "OURS", "pim", "A3", SCALE_SUB1K, idx,
                    access_mode="reuse", repeats=1,
                    mg_k=mk, region_n=64, detect_window=1024, folder_tag="sweep_mk",
                )
            )
    for dw in (512, 1024, 2048):
        for idx in range(n_rep):
            rows.append(
                make_spec(
                    "sensitivity", f"Sens-Ed{dw}", "DEC", "OURS", "pim", "A3", SCALE_SUB1K, idx,
                    access_mode="reuse", repeats=1,
                    mg_k=31, region_n=64, detect_window=dw, folder_tag="sweep_ed",
                )
            )
    for dis_epi, label in ((False, "Sens-EpiON"), (True, "Sens-EpiOFF")):
        for idx in range(n_rep):
            rows.append(
                make_spec(
                    "sensitivity", label, "DEC", "OURS", "pim", "A5", SCALE_SUB1K, idx,
                    access_mode="reuse", repeats=1,
                    ecc_mode="HBM3_SILENT_CE",
                    mg_k=31, region_n=64, detect_window=1024,
                    disable_epilogue_scrub=dis_epi, folder_tag="sweep_epi",
                )
            )
    return rows


def run_one(spec: dict) -> dict:
    out = Path(spec["out"])
    result_path = out / "result.json"
    if result_path.exists():
        try:
            existing = json.loads(result_path.read_text())
            if (
                existing.get("status") == "SUCCESS"
                and existing.get("schema_version") == SCHEMA_VERSION
                and existing.get("swap_mode") == spec["swap_mode"]
                and existing.get("access_mode") == spec["access_mode"]
                and int(existing.get("repeats", 1)) == int(spec["repeats"])
                and existing.get("ecc_mode", "HBM2_SECDED") == spec["ecc_mode"]
                and existing.get("mapping_mode", "rot_xor") == spec["mapping_mode"]
                and bool(existing.get("boundary_coupling", True)) == bool(spec["boundary_coupling"])
                and existing.get("device_arch", "HBM2_x64") == spec["device_arch"]
                and int(existing.get("mg_k", 31)) == int(spec["mg_k"])
                and int(existing.get("region_n", 64)) == int(spec["region_n"])
                and int(existing.get("detect_window", 1024)) == int(spec["detect_window"])
                and bool(existing.get("disable_gate", False)) == bool(spec["disable_gate"])
                and bool(existing.get("disable_epilogue_scrub", False)) == bool(spec["disable_epilogue_scrub"])
            ):
                existing["kind"] = spec["kind"]
                existing["label"] = spec["label"]
                existing["hc_target"] = spec["hc_target"]
                existing["device_arch"] = spec["device_arch"]
                existing["out"] = str(out)
                return existing
        except json.JSONDecodeError:
            pass

    out.mkdir(parents=True, exist_ok=True)
    env = os.environ.copy()
    anaconda_lib = Path("/opt/data/data/anaconda3/lib")
    if anaconda_lib.is_dir():
        existing_ld = env.get("LD_LIBRARY_PATH", "")
        env["LD_LIBRARY_PATH"] = f"{anaconda_lib}:{existing_ld}" if existing_ld else str(anaconda_lib)

    dev_ini, sys_ini = (
        (DEVICE_HBM3_X32, SYSTEM_HBM3_X32)
        if spec["device_arch"] == "HBM3_x32"
        else (DEVICE_HBM2, SYSTEM)
    )
    env.update({
        "PHASE3_CL_RUN": "cell",
        "PHASE3_DEVICE_INI": str(dev_ini),
        "PHASE3_SYSTEM_INI": str(sys_ini),
        "PHASE3_OUT": str(out),
        "PHASE3_WORKLOAD": spec["workload"],
        "PHASE3_SCHEME": spec["scheme"],
        "PHASE3_ATTACK": spec["attack"],
        "PHASE3_SCALE": f"{spec['scale']:.8f}",
        "PHASE3_INDEX": str(spec["index"]),
        "PHASE3_PARA_P": f"{spec['para_p']:.8f}",
        "PHASE3_SEED": str(spec["seed"]),
        "PHASE3_SWAP_MODE": spec["swap_mode"],
        "PHASE3_ACCESS": spec["access_mode"],
        "PHASE3_REPEAT": str(spec["repeats"]),
        "PHASE3_ECC_MODE": spec["ecc_mode"],
        "PHASE3_MAPPING_MODE": spec["mapping_mode"],
        "PHASE3_DISABLE_BOUNDARY_COUPLING": "0" if spec["boundary_coupling"] else "1",
        "PHASE3_MG_K": str(spec["mg_k"]),
        "PHASE3_REGION_N": str(spec["region_n"]),
        "PHASE3_DETECT_WINDOW": str(spec["detect_window"]),
        "PHASE3_DISABLE_GATE": "1" if spec.get("disable_gate") else "0",
        "PHASE3_DISABLE_EPILOGUE_SCRUB": "1" if spec.get("disable_epilogue_scrub") else "0",
    })
    cmd = [
        str(SIM),
        "--gtest_filter=Phase3ClosedLoop.Cell",
        "--cl-cell",
        "--swap-mode", spec["swap_mode"],
        "--access-mode", spec["access_mode"],
        "--repeats", str(spec["repeats"]),
        "--gen-mode", "HBM2",
        "--ecc-mode", spec["ecc_mode"],
        "--mapping-mode", spec["mapping_mode"],
        "--mg-k", str(spec["mg_k"]),
        "--region-n", str(spec["region_n"]),
        "--detect-window", str(spec["detect_window"]),
    ]
    if not spec["boundary_coupling"]:
        cmd.append("--disable-boundary-coupling")
    if spec.get("disable_gate"):
        cmd.append("--disable-gate")
    if spec.get("disable_epilogue_scrub"):
        cmd.append("--disable-epilogue-scrub")
    try:
        with (out / "gtest.log").open("w") as handle:
            completed = subprocess.run(
                cmd, cwd=str(out), env=env, stdout=handle, stderr=subprocess.STDOUT, timeout=7200,
            )
    except subprocess.TimeoutExpired:
        return {"status": "FAILED", "error": "timeout", "out": str(out), **spec}
    if not result_path.exists():
        return {"status": "FAILED", "error": f"exit {completed.returncode}", "out": str(out), **spec}

    payload = json.loads(result_path.read_text())
    payload["schema_version"] = SCHEMA_VERSION
    payload["kind"] = spec["kind"]
    payload["label"] = spec["label"]
    payload["hc_target"] = spec["hc_target"]
    payload["device_arch"] = spec["device_arch"]
    payload.setdefault("mg_k", spec["mg_k"])
    payload.setdefault("region_n", spec["region_n"])
    payload.setdefault("detect_window", spec["detect_window"])
    payload.setdefault("disable_gate", spec["disable_gate"])
    payload.setdefault("disable_epilogue_scrub", spec["disable_epilogue_scrub"])
    payload["out"] = str(out)
    result_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8", newline="\n")
    return payload


def run_pool(specs: list, title: str) -> list:
    if not specs:
        return []
    found = []
    with ProcessPoolExecutor(max_workers=WORKERS) as executor:
        futures = [executor.submit(run_one, spec) for spec in specs]
        for future in as_completed(futures):
            row = future.result()
            found.append(row)
            if len(found) % 20 == 0 or row.get("status") != "SUCCESS":
                print(
                    f"[{title}] {len(found)}/{len(specs)} {row.get('status')} "
                    f"{row.get('label')} {row.get('workload')} {row.get('attack')}",
                    flush=True,
                )
    print(f"[{title}] completed {len(found)}/{len(specs)}", flush=True)
    return found


def enrich_row(raw: dict, path: Path | None = None) -> dict:
    outcome_obj = classify(
        status=raw.get("status", "FAILED"),
        bit_exact=bool(raw.get("bit_exact", False)),
        flip_count=int(raw.get("flips", 0) or 0),
        replayed=bool(raw.get("replayed", False)),
        withheld=bool(raw.get("withheld", False)),
        recovery_failed=bool(raw.get("recovery_failed", False)),
        phase2_status=str(raw.get("phase2_status") or ""),
        latent_flips=int(raw.get("latent_flips", 0) or 0),
    )
    name = "" if outcome_obj is None else outcome_obj["outcome"]
    cycles = float(raw.get("cycles") or 0)
    items = float(raw.get("useful_pim_items") or raw.get("pim_items") or 0)
    throughput = 0.0
    if name not in ("", "O5", "O6") and cycles > 0:
        throughput = items / cycles

    energy = compute_energy_nj(raw)
    kind = raw.get("kind", "")
    if not kind and path is not None:
        kind = path.parent.parent.name
    label = raw.get("label", "")
    if not label and path is not None:
        label = path.parent.name.split("_", 1)[0]

    return {
        "schema_version": raw.get("schema_version", ""),
        "kind": kind,
        "label": label,
        "device_arch": raw.get("device_arch", "HBM2_x64"),
        "workload": raw.get("workload", ""),
        "scheme": raw.get("scheme", ""),
        "swap_mode": raw.get("swap_mode", ""),
        "attack": raw.get("attack", ""),
        "ecc_mode": raw.get("ecc_mode", "HBM2_SECDED"),
        "mapping_mode": raw.get("mapping_mode", "rot_xor"),
        "boundary_coupling": bool(raw.get("boundary_coupling", True)),
        "access_mode": raw.get("access_mode", "reuse"),
        "repeats": int(raw.get("repeats", 1) or 1),
        "scale": float(raw.get("scale", 1.0) or 1.0),
        "hc_target": float(raw.get("hc_target", HC_FIRST_MIN * float(raw.get("scale", 1.0) or 1.0))),
        "mg_k": int(raw.get("mg_k", 31) or 31),
        "region_n": int(raw.get("region_n", 64) or 64),
        "detect_window": int(raw.get("detect_window", 1024) or 1024),
        "index": int(raw.get("index", 0) or 0),
        "seed": int(raw.get("seed", 0) or 0),
        "status": raw.get("status", ""),
        "outcome": name,
        "flips": int(raw.get("flips", 0) or 0),
        "latent_flips": int(raw.get("latent_flips", 0) or 0),
        "cycles": cycles,
        "pim_items": int(raw.get("pim_items", 0) or 0),
        "useful_pim_items": int(items),
        "replay_pim_items": int(raw.get("replay_pim_items", 0) or 0),
        "effective_throughput": throughput,
        "swap_cycles": int(raw.get("swap_cycles", 0) or 0),
        "swap_count": int(raw.get("swap_count", 0) or 0),
        "swap_ab_acts": int(raw.get("swap_ab_acts", 0) or 0),
        "swap_bank_acts": int(raw.get("swap_bank_acts", 0) or 0),
        "swap_dq_bytes": int(raw.get("swap_dq_bytes", 0) or 0),
        "swap_bank_grf_bytes": int(raw.get("swap_bank_grf_bytes", 0) or 0),
        "para_cycles": int(raw.get("para_cycles", 0) or 0),
        "para_commands": int(raw.get("para_commands", 0) or 0),
        "para_sb_commands": int(raw.get("para_sb_commands", 0) or 0),
        "para_ab_commands": int(raw.get("para_ab_commands", 0) or 0),
        "reg_ref_count": int(raw.get("reg_ref_count", 0) or 0),
        "reg_ref_cycles": int(raw.get("reg_ref_cycles", 0) or 0),
        "reg_ref_bank_acts": int(raw.get("reg_ref_bank_acts", 0) or 0),
        "epilogue_scrub_rows": int(raw.get("epilogue_scrub_rows", 0) or 0),
        "epilogue_scrub_cycles": int(raw.get("epilogue_scrub_cycles", 0) or 0),
        "replay_attempts": int(raw.get("replay_attempts", 0) or 0),
        "nested_faults": int(raw.get("nested_faults", 0) or 0),
        "ecs_alerts": int(raw.get("ecs_alerts", 0) or 0),
        "ondie_sec_miscorrects": int(raw.get("ondie_sec_miscorrects", 0) or 0),
        "l2_exhausted": bool(raw.get("l2_exhausted", False)),
        "total_bank_acts": int(raw.get("total_bank_acts", 0) or 0),
        "c_effective": float(raw.get("c_effective", 2.0) or 2.0),
        "r0": int(raw.get("r0", 0) or 0),
        "r1": int(raw.get("r1", 0) or 0),
        "bit_exact": bool(raw.get("bit_exact", False)),
        "replayed": bool(raw.get("replayed", False)),
        "withheld": bool(raw.get("withheld", False)),
        "recovery_failed": bool(raw.get("recovery_failed", False)),
        "misrecovered": int(raw.get("misrecovered", 0) or 0),
        "error": raw.get("error", ""),
        **{k: f"{v:.4f}" for k, v in energy.items()},
    }


def load_kind(kind: str) -> list:
    root = RUNS / kind
    if not root.exists():
        return []
    rows = []
    for path in sorted(root.glob("*/result.json")):
        try:
            raw = json.loads(path.read_text())
        except json.JSONDecodeError:
            continue
        rows.append(enrich_row(raw, path=path))
    return rows


def write_csv(path: Path, rows: list, fields: list) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow(row)


def summarize_benign(rows_14k: list, rows_scale: list, rows_x32: list) -> None:
    def mean_of(items: list, key: str) -> float:
        vals = [float(x[key]) for x in items]
        return sum(vals) / len(vals) if vals else 0.0

    def build_benign_summary(rows: list, include_hc: bool = False) -> tuple[list, list]:
        none_cyc = {}
        grouped = {}
        for r in rows:
            if r["status"] != "SUCCESS":
                continue
            cfg = (
                (round(float(r["hc_target"])), r["workload"], r["access_mode"], r["repeats"], r["device_arch"])
                if include_hc
                else (r["workload"], r["access_mode"], r["repeats"], r["device_arch"])
            )
            grouped.setdefault((cfg, r["label"]), []).append(r)
            if r["label"] == "NONE":
                none_cyc.setdefault(cfg, []).append(float(r["cycles"]))

        summary = []
        energy = []
        for (cfg, label), items in sorted(grouped.items()):
            if include_hc:
                hc_tag, workload, access_mode, repeats, device_arch = cfg
            else:
                hc_tag = 14531
                workload, access_mode, repeats, device_arch = cfg
            base_cyc = sum(none_cyc[cfg]) / len(none_cyc[cfg]) if cfg in none_cyc else 0.0
            m_cyc = mean_of(items, "cycles")
            ovh_pct = (100.0 * (m_cyc - base_cyc) / base_cyc) if base_cyc > 0 else 0.0
            row = {
                "hc_target": hc_tag, "scale": f"{items[0]['scale']:.6f}",
                "device_arch": device_arch, "workload": workload,
                "access_mode": access_mode, "repeats": repeats,
                "label": label, "scheme": items[0]["scheme"], "swap_mode": items[0]["swap_mode"],
                "n_success": len(items),
                "mean_cycles": f"{m_cyc:.1f}", "none_cycles": f"{base_cyc:.1f}",
                "overhead_pct": f"{ovh_pct:.4f}",
                "mean_swap_count": f"{mean_of(items, 'swap_count'):.2f}",
                "mean_swap_cycles": f"{mean_of(items, 'swap_cycles'):.1f}",
                "mean_swap_ab_acts": f"{mean_of(items, 'swap_ab_acts'):.1f}",
                "mean_swap_bank_acts": f"{mean_of(items, 'swap_bank_acts'):.1f}",
                "mean_swap_dq_bytes": f"{mean_of(items, 'swap_dq_bytes'):.1f}",
                "mean_swap_bank_grf_bytes": f"{mean_of(items, 'swap_bank_grf_bytes'):.1f}",
                "mean_para_commands": f"{mean_of(items, 'para_commands'):.2f}",
                "mean_reg_ref_count": f"{mean_of(items, 'reg_ref_count'):.2f}",
                "mean_reg_ref_cycles": f"{mean_of(items, 'reg_ref_cycles'):.1f}",
                "mean_epilogue_scrub_rows": f"{mean_of(items, 'epilogue_scrub_rows'):.2f}",
                "mean_epilogue_scrub_cycles": f"{mean_of(items, 'epilogue_scrub_cycles'):.1f}",
                "mean_mitigation_energy_cons_nj": f"{mean_of(items, 'mitigation_energy_cons_nj'):.2f}",
                "mean_mitigation_energy_typ_nj": f"{mean_of(items, 'mitigation_energy_typ_nj'):.2f}",
                "c_effective": f"{mean_of(items, 'c_effective'):.4f}",
                "r0": items[0]["r0"], "r1": items[0]["r1"],
            }
            summary.append(row)
            if not include_hc:
                energy.append({
                    "module": items[0]["kind"], "hc_target": str(hc_tag),
                    "device_arch": device_arch, "workload": workload,
                    "access_mode": access_mode, "repeats": repeats,
                    "label": label, "swap_mode": items[0]["swap_mode"],
                    "mean_swap_count": f"{mean_of(items, 'swap_count'):.2f}",
                    "swap_act_energy_nj": f"{mean_of(items, 'swap_act_energy_nj'):.2f}",
                    "swap_data_energy_cons_nj": f"{mean_of(items, 'swap_data_energy_cons_nj'):.2f}",
                    "swap_data_energy_typ_nj": f"{mean_of(items, 'swap_data_energy_typ_nj'):.2f}",
                    "para_energy_nj": f"{mean_of(items, 'para_energy_nj'):.2f}",
                    "reg_ref_energy_nj": f"{mean_of(items, 'reg_ref_energy_nj'):.2f}",
                    "mitigation_energy_cons_nj": f"{mean_of(items, 'mitigation_energy_cons_nj'):.2f}",
                    "mitigation_energy_typ_nj": f"{mean_of(items, 'mitigation_energy_typ_nj'):.2f}",
                })
        return summary, energy

    sum_14k, energy_14k = build_benign_summary(rows_14k, include_hc=False)
    sum_scale, _ = build_benign_summary(rows_scale, include_hc=True)
    sum_x32, energy_x32 = build_benign_summary(rows_x32, include_hc=False)
    energy_rows = energy_14k + energy_x32

    write_csv(RESULTS / "Benign_14k_runs.csv", rows_14k, RAW_FIELDS)
    write_csv(RESULTS / "Benign_scale_runs.csv", rows_scale, RAW_FIELDS)
    write_csv(RESULTS / "Benign_hbm3_x32_runs.csv", rows_x32, RAW_FIELDS)
    if sum_14k:
        write_csv(RESULTS / "Benign_14k_summary.csv", sum_14k, list(sum_14k[0].keys()))
    if sum_scale:
        write_csv(RESULTS / "Benign_scaling_summary.csv", sum_scale, list(sum_scale[0].keys()))
    if sum_x32:
        write_csv(RESULTS / "Benign_hbm3_x32_summary.csv", sum_x32, list(sum_x32[0].keys()))
    if energy_rows:
        write_csv(RESULTS / "Energy_comparison.csv", energy_rows, list(energy_rows[0].keys()))


def summarize_closed_loop(rows: list, out_runs: Path, out_summary: Path) -> None:
    grouped = {}
    for r in rows:
        key = (
            r["workload"], r["label"], r["scheme"], r["swap_mode"], r["attack"],
            float(r["scale"]), r.get("device_arch", "HBM2_x64"),
            r.get("ecc_mode", "HBM2_SECDED"), r.get("mapping_mode", "rot_xor"),
            bool(r.get("boundary_coupling", True)),
            int(r.get("mg_k", 31) or 31),
            int(r.get("region_n", 64) or 64),
            int(r.get("detect_window", 1024) or 1024),
        )
        grouped.setdefault(key, []).append(r)

    summary = []
    for key, samples in sorted(grouped.items()):
        (workload, label, scheme, swap_mode, attack, scale,
         device_arch, ecc_mode, mapping_mode, boundary_coupling,
         mg_k, region_n, detect_window) = key
        success = [s for s in samples if s["status"] == "SUCCESS" and s["outcome"]]
        counts = {name: 0 for name in ("O1", "O2", "O3", "O4", "O5", "O6")}
        for s in success:
            counts[s["outcome"]] += 1
        n = len(success)
        rate, low, high = wilson(counts["O6"], n) if n else (None, None, None)
        upper = zero_escape_upper(n) if n and counts["O6"] == 0 else None
        mean = lambda k: (sum(float(s[k]) for s in success) / n) if n else 0.0
        summary.append({
            "workload": workload, "label": label, "scheme": scheme, "swap_mode": swap_mode,
            "attack": attack, "scale": scale, "device_arch": device_arch,
            "ecc_mode": ecc_mode, "mapping_mode": mapping_mode,
            "boundary_coupling": boundary_coupling,
            "mg_k": mg_k, "region_n": region_n, "detect_window": detect_window,
            "n_success": n, "n_failed": len(samples) - n,
            "O1": counts["O1"], "O2": counts["O2"], "O3": counts["O3"],
            "O4": counts["O4"], "O5": counts["O5"], "O6": counts["O6"],
            "o6_rate": "" if rate is None else f"{rate:.8f}",
            "wilson_low": "" if low is None else f"{low:.8f}",
            "wilson_high": "" if high is None else f"{high:.8f}",
            "zero_escape_upper": "" if upper is None else f"{upper:.8f}",
            "mean_latent_flips": f"{mean('latent_flips'):.6f}",
            "mean_flips": f"{mean('flips'):.6f}",
            "mean_ecs_alerts": f"{mean('ecs_alerts'):.3f}",
            "mean_ondie_sec_miscorrects": f"{mean('ondie_sec_miscorrects'):.6f}",
            "mean_cycles": f"{mean('cycles'):.1f}",
            "mean_swap_cycles": f"{mean('swap_cycles'):.1f}",
            "mean_swap_count": f"{mean('swap_count'):.2f}",
            "mean_swap_dq_bytes": f"{mean('swap_dq_bytes'):.1f}",
            "mean_reg_ref_count": f"{mean('reg_ref_count'):.2f}",
            "mean_epilogue_scrub_rows": f"{mean('epilogue_scrub_rows'):.2f}",
            "mean_epilogue_scrub_cycles": f"{mean('epilogue_scrub_cycles'):.1f}",
            "mean_replay_attempts": f"{mean('replay_attempts'):.3f}",
            "mean_nested_faults": f"{mean('nested_faults'):.3f}",
            "mean_mitigation_energy_cons_nj": f"{mean('mitigation_energy_cons_nj'):.2f}",
            "mean_mitigation_energy_typ_nj": f"{mean('mitigation_energy_typ_nj'):.2f}",
            "mean_effective_throughput": f"{mean('effective_throughput'):.8e}",
            "misrecovered": sum(1 for s in success if int(s.get("misrecovered", 0) or 0) > 0),
        })
    write_csv(out_runs, rows, RAW_FIELDS)
    if summary:
        write_csv(out_summary, summary, list(summary[0].keys()))


def summarize() -> None:
    rows_14k = load_kind("benign_14k")
    rows_scale = load_kind("benign_scale")
    rows_x32 = load_kind("benign_hbm3_x32")
    summarize_benign(rows_14k, rows_scale, rows_x32)

    a5_rows = load_kind("a5_focus")
    summarize_closed_loop(a5_rows, RESULTS / "A5_focus_runs.csv", RESULTS / "A5_focus_summary.csv")

    ecc_rows = load_kind("hbm3_ecc")
    summarize_closed_loop(ecc_rows, RESULTS / "HBM3_ecc_runs.csv", RESULTS / "HBM3_ecc_summary.csv")

    sub1k_rows = load_kind("sub1k")
    sub1k_ref_rows = load_kind("sub1k_ref")
    summarize_closed_loop(sub1k_rows, RESULTS / "Sub1k_runs.csv", RESULTS / "Sub1k_summary.csv")
    summarize_closed_loop(sub1k_ref_rows, RESULTS / "Sub1k_benign_runs.csv", RESULTS / "Sub1k_benign_summary.csv")

    real100_rows = load_kind("real100")
    summarize_closed_loop(real100_rows, RESULTS / "Real100_runs.csv", RESULTS / "Real100_summary.csv")

    ablations_rows = load_kind("ablations")
    summarize_closed_loop(ablations_rows, RESULTS / "Ablations_runs.csv", RESULTS / "Ablations_summary.csv")

    sensitivity_rows = load_kind("sensitivity")
    summarize_closed_loop(sensitivity_rows, RESULTS / "Sensitivity_runs.csv", RESULTS / "Sensitivity_summary.csv")
    print(f"Summarized into {RESULTS}", flush=True)


def run_smoke() -> None:
    if not SIM.exists():
        raise SystemExit(f"Simulator binary not built yet: {SIM}. Run bash phase3_exp/scripts/build_phase3.sh first.")
    cmd = [
        str(SIM),
        "--gtest_filter=Phase3ClosedLoop.UnitMechanisms:Phase3ClosedLoop.BasicClosedLoopSmoke",
    ]
    smoke_dir = RUNS / "smoke"
    smoke_dir.mkdir(parents=True, exist_ok=True)
    env = os.environ.copy()
    anaconda_lib = Path("/opt/data/data/anaconda3/lib")
    if anaconda_lib.is_dir():
        existing_ld = env.get("LD_LIBRARY_PATH", "")
        env["LD_LIBRARY_PATH"] = f"{anaconda_lib}:{existing_ld}" if existing_ld else str(anaconda_lib)
    env.update({
        "PHASE3_DEVICE_INI": str(DEVICE_HBM2),
        "PHASE3_SYSTEM_INI": str(SYSTEM),
        "PHASE3_OUT": str(smoke_dir),
    })
    completed = subprocess.run(cmd, cwd=str(smoke_dir), env=env)
    if completed.returncode != 0:
        raise SystemExit(f"Unit/Smoke gtest failed with code {completed.returncode}")

    smoke_specs = [
        make_spec("smoke", "NONE", "DEC", "NONE", "mc", "NO_ATK", 1.0, 0, access_mode="reuse", repeats=4, hc_target=14531),
        make_spec("smoke", "REG_REF", "DEC", "REG_REF", "mc", "NO_ATK", 1.0, 0, access_mode="reuse", repeats=4, hc_target=14531),
        make_spec("smoke", "ReLoop-MC", "W4", "OURS", "mc", "NO_ATK", 2000.0 / HC_FIRST_MIN, 0, access_mode="reuse", repeats=1, hc_target=2000),
        make_spec("smoke", "ReLoop-PIM", "W4", "OURS", "pim", "NO_ATK", 2000.0 / HC_FIRST_MIN, 0, access_mode="reuse", repeats=1, hc_target=2000),
        make_spec("smoke", "ReLoop-PIM-x32", "DEC", "OURS", "pim", "NO_ATK", 1.0, 0, access_mode="reuse", repeats=1, hc_target=14531, ecc_mode="HBM3_ECS", device_arch="HBM3_x32"),
        make_spec("smoke", "ReLoop-PIM-NoGate", "DEC", "OURS-NOGATE", "pim", "A1", SCALE_SUB1K, 0, access_mode="reuse", repeats=1, disable_gate=True),
        make_spec("smoke", "Hybrid-Uncoupled", "DEC", "HYBRID_UNCOUPLED", "pim", "A1", SCALE_SUB1K, 0, access_mode="reuse", repeats=1, mapping_mode="xor", boundary_coupling=False, disable_epilogue_scrub=True),
    ]
    rows = run_pool(smoke_specs, "smoke")
    by_label = {r["label"]: r for r in rows}
    for label, r in by_label.items():
        if r.get("status") != "SUCCESS":
            raise SystemExit(f"Smoke cell failed: {label} -> {r}")
    mc_cyc = int(by_label["ReLoop-MC"].get("swap_cycles", 0))
    pim_cyc = int(by_label["ReLoop-PIM"].get("swap_cycles", 0))
    pim_dq = int(by_label["ReLoop-PIM"].get("swap_dq_bytes", -1))
    print(f"SMOKE_OK mc_swap_cycles={mc_cyc} pim_swap_cycles={pim_cyc} pim_dq_bytes={pim_dq}", flush=True)
    if pim_dq != 0 or pim_cyc >= mc_cyc:
        raise SystemExit("Smoke invariant violated: expected pim_dq==0 and pim_swap_cycles < mc_swap_cycles")


def run_e2_faithful() -> list:
    from phase3_exp.mc.e2_revise import write_faithful_security

    try:
        commit = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=str(ROOT), text=True).strip()
    except Exception:
        commit = "unknown"
    trials = 20 if QUICK else 200
    out_csv = RESULTS / "E2_faithful_security.csv"
    rows = write_faithful_security(out_csv, commit=commit, trials=trials, swap_acts=8, workers=WORKERS)
    print(f"[e2_faithful] wrote {len(rows)} rows (trials={trials}) -> {out_csv}", flush=True)
    return rows


def main() -> None:
    phase = sys.argv[1] if len(sys.argv) > 1 else "all"
    if phase == "smoke":
        run_smoke()
        return
    if phase in ("all", "benign"):
        run_pool(benign_specs(), "benign")
    if phase in ("all", "a5_focus"):
        run_pool(a5_focus_specs(), "a5_focus")
    if phase in ("all", "hbm3_ecc"):
        run_pool(hbm3_ecc_specs(), "hbm3_ecc")
    if phase in ("all", "sub1k"):
        run_pool(sub1k_specs(), "sub1k")
    if phase in ("all", "real100"):
        run_pool(real100_specs(), "real100")
    if phase in ("all", "ablations"):
        run_pool(ablations_specs(), "ablations")
    if phase in ("all", "sensitivity"):
        run_pool(sensitivity_specs(), "sensitivity")
    if phase in ("all", "e2_faithful"):
        run_e2_faithful()
    if phase in ("all", "benign", "a5_focus", "hbm3_ecc", "sub1k", "real100", "ablations", "sensitivity", "summarize"):
        summarize()


if __name__ == "__main__":
    main()
