#!/usr/bin/env python3
"""Unified cycle-accurate M4 campaign runner: Bank-Local PIM-Swap (ReLoop-PIM) vs MC (ReLoop-MC).

Writes exclusively under phase3_exp/runs/M4_pimswap/ and phase3_exp/results/m4_pimswap/,
leaving m3/, m3_clean/, pim-phase1/, and pim-phase2/ completely untouched.

Modules:
  1. benign  - Real-14.5K sustained benign overhead + HC threshold scaling + swap energy model
  2. sub1k   - Future sub-1K technology scaling (1/16 scale, W2 & DEC x A1/A3/A4 + REACT-Full)
  3. real50  - Real-14.5K closed-loop attacks (DEC x A1/A2/A3/A4, N=50 -> Rule-of-Three <= 6%)
  4. smoke   - UnitMechanisms + BasicClosedLoopSmoke + quick PIM-vs-MC functional check
  5. all     - benign + sub1k + real50 + summarize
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
RESULTS = EXP / "results/m4_pimswap"
RUNS = EXP / "runs/M4_pimswap"
SIM_BASE = 20261122
HC_FIRST_MIN = 14531.0
PARA_P_14K = 0.01171875
SCALE_SUB1K = 1.0 / 16.0
QUICK = os.environ.get("M4_QUICK", "0") == "1"
WORKERS = int(os.environ.get("M4_WORKERS", str(min(96, max(4, (os.cpu_count() or 8) - 8)))))

# [LIT] HBM2 / Aquabolt-XL unit energy parameters (O'Connor MICRO'17; Lee ISCA'21)
E_ACT_PRE_NJ = 1.30
E_BANK_GRF_PJ_PER_BIT = 0.85
E_TSV_DQ_CONSERVATIVE_PJ_PER_BIT = 3.90
E_TSV_DQ_TYPICAL_PJ_PER_BIT = 7.00

RAW_FIELDS = [
    "kind", "label", "workload", "scheme", "swap_mode", "attack", "access_mode", "repeats",
    "scale", "hc_target", "index", "seed", "status", "outcome",
    "flips", "latent_flips", "cycles", "pim_items", "useful_pim_items", "replay_pim_items",
    "effective_throughput", "swap_cycles", "swap_count", "swap_ab_acts", "swap_bank_acts",
    "swap_dq_bytes", "swap_bank_grf_bytes", "para_cycles", "para_commands",
    "para_sb_commands", "para_ab_commands", "total_bank_acts", "c_effective", "r0", "r1",
    "swap_act_energy_nj", "swap_data_energy_cons_nj", "swap_data_energy_typ_nj",
    "para_energy_nj", "mitigation_energy_cons_nj", "mitigation_energy_typ_nj",
    "bit_exact", "replayed", "withheld", "recovery_failed", "misrecovered", "error",
]


def grid_seed(grid: str, index: int) -> int:
    mixed = (SIM_BASE + zlib.crc32(grid.encode("utf-8")) + index) % (2**31)
    return int(mixed)


def compute_energy_nj(raw: dict) -> dict:
    """Compute per-run swap & PARA mitigation energy (nJ) from hardware activity counts."""
    swap_bank_acts = float(raw.get("swap_bank_acts", 0) or 0)
    swap_dq_bytes = float(raw.get("swap_dq_bytes", 0) or 0)
    swap_grf_bytes = float(raw.get("swap_bank_grf_bytes", 0) or 0)
    para_sb = float(raw.get("para_sb_commands", 0) or 0)
    para_ab = float(raw.get("para_ab_commands", 0) or 0)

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
    return {
        "swap_act_energy_nj": swap_act_nj,
        "swap_data_energy_cons_nj": swap_data_cons_nj,
        "swap_data_energy_typ_nj": swap_data_typ_nj,
        "para_energy_nj": para_nj,
        "mitigation_energy_cons_nj": swap_act_nj + swap_data_cons_nj + para_nj,
        "mitigation_energy_typ_nj": swap_act_nj + swap_data_typ_nj + para_nj,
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
) -> dict:
    hc_val = HC_FIRST_MIN * scale if hc_target is None else float(hc_target)
    hc_tag = int(round(hc_val))
    grid = f"{kind}|{workload}|{attack}|{scale:.6f}|{access_mode}|r{repeats}"
    para_p = PARA_P_14K if scheme == "PARA" else 0.0
    folder = f"{label}_{workload}_{attack}_{access_mode}_r{repeats}_h{hc_tag}_{index}"
    return {
        "kind": kind,
        "label": label,
        "workload": workload,
        "scheme": scheme,
        "swap_mode": swap_mode,
        "attack": attack,
        "access_mode": access_mode,
        "repeats": repeats,
        "scale": scale,
        "hc_target": hc_val,
        "index": index,
        "para_p": para_p,
        "seed": grid_seed(grid, index),
        "out": str(RUNS / kind / folder),
    }


def benign_specs() -> list:
    rows = []
    # Module 1A: Sustained real-14.5K benign overhead across workloads & access modes
    variants = [
        ("NONE", "NONE", "mc"),
        ("PARA", "PARA", "mc"),
        ("FIX-MC", "FIX", "mc"),
        ("ADA-MC", "ADA", "mc"),
        ("ADA-PIM", "ADA", "pim"),
        ("ReLoop-MC", "OURS", "mc"),
        ("ReLoop-PIM", "OURS", "pim"),
    ]
    n_rep = 1 if QUICK else 3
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

    # Module 1B: Benign threshold-scaling sweep down to sub-1K
    scale_variants = [
        ("NONE", "NONE", "mc"),
        ("PARA", "PARA", "mc"),
        ("FIX-MC", "FIX", "mc"),
        ("ADA-MC", "ADA", "mc"),
        ("ReLoop-MC", "OURS", "mc"),
        ("ReLoop-PIM", "OURS", "pim"),
    ]
    n_scale = 1 if QUICK else 2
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
    return rows


def sub1k_specs() -> list:
    rows = []
    variants = [
        ("NONE", "NONE", "mc", 50),
        ("REACT-Full", "REACT_B0", "mc", 50),
        ("REACT-Sel", "REACT", "mc", 50),
        ("PARA", "PARA", "mc", 50),
        ("FIX-MC", "FIX", "mc", 50),
        ("ADA-MC", "ADA", "mc", 50),
        ("ReLoop-MC", "OURS", "mc", 50),
        ("ReLoop-PIM", "OURS", "pim", 100),
    ]
    for workload in ("W2", "DEC"):
        # Attack cells (A1, A3, A4)
        for attack in ("A1", "A3", "A4"):
            for label, scheme, swap_mode, count in variants:
                eff_count = 20 if (label == "FIX-MC" and attack == "A3") else count
                if QUICK:
                    eff_count = 4
                for idx in range(eff_count):
                    rows.append(
                        make_spec(
                            "sub1k", label, workload, scheme, swap_mode, attack, SCALE_SUB1K, idx,
                            access_mode="reuse", repeats=1,
                        )
                    )
        # Single-pass NO_ATK reference under identical 1/16 configuration
        ref_count = 2 if QUICK else 4
        for label, scheme, swap_mode, _ in variants:
            for idx in range(ref_count):
                rows.append(
                    make_spec(
                        "sub1k_ref", label, workload, scheme, swap_mode, "NO_ATK", SCALE_SUB1K, idx,
                        access_mode="reuse", repeats=1,
                    )
                )
    return rows


def real50_specs() -> list:
    rows = []
    variants = [
        ("NONE", "NONE", "mc"),
        ("REACT-Sel", "REACT", "mc"),
        ("FIX-MC", "FIX", "mc"),
        ("ReLoop-PIM", "OURS", "pim"),
    ]
    count = 4 if QUICK else 50
    for attack in ("A1", "A2", "A3", "A4"):
        for label, scheme, swap_mode in variants:
            for idx in range(count):
                rows.append(
                    make_spec(
                        "real50", label, "DEC", scheme, swap_mode, attack, 1.0, idx,
                        access_mode="reuse", repeats=1,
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
                and existing.get("swap_mode") == spec["swap_mode"]
                and existing.get("access_mode") == spec["access_mode"]
                and int(existing.get("repeats", 1)) == int(spec["repeats"])
            ):
                existing["kind"] = spec["kind"]
                existing["label"] = spec["label"]
                existing["hc_target"] = spec["hc_target"]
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

    env.update({
        "PHASE3_CL_RUN": "cell",
        "PHASE3_DEVICE_INI": str(DEVICE_HBM2),
        "PHASE3_SYSTEM_INI": str(SYSTEM),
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
    })
    cmd = [
        str(SIM),
        "--gtest_filter=Phase3ClosedLoop.Cell",
        "--cl-cell",
        "--swap-mode", spec["swap_mode"],
        "--access-mode", spec["access_mode"],
        "--repeats", str(spec["repeats"]),
        "--gen-mode", "HBM2",
    ]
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
    payload["kind"] = spec["kind"]
    payload["label"] = spec["label"]
    payload["hc_target"] = spec["hc_target"]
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
        "kind": kind,
        "label": label,
        "workload": raw.get("workload", ""),
        "scheme": raw.get("scheme", ""),
        "swap_mode": raw.get("swap_mode", ""),
        "attack": raw.get("attack", ""),
        "access_mode": raw.get("access_mode", "reuse"),
        "repeats": int(raw.get("repeats", 1) or 1),
        "scale": float(raw.get("scale", 1.0) or 1.0),
        "hc_target": float(raw.get("hc_target", HC_FIRST_MIN * float(raw.get("scale", 1.0) or 1.0))),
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


def summarize_benign(rows_14k: list, rows_scale: list) -> None:
    def mean_of(items: list, key: str) -> float:
        vals = [float(x[key]) for x in items]
        return sum(vals) / len(vals) if vals else 0.0

    # 1A Summary against matching NONE baseline
    none_14k = {}
    grouped_14k = {}
    for r in rows_14k:
        if r["status"] != "SUCCESS":
            continue
        cfg = (r["workload"], r["access_mode"], r["repeats"])
        grouped_14k.setdefault((cfg, r["label"]), []).append(r)
        if r["label"] == "NONE":
            none_14k.setdefault(cfg, []).append(float(r["cycles"]))

    sum_14k = []
    energy_rows = []
    for (cfg, label), items in sorted(grouped_14k.items()):
        workload, access_mode, repeats = cfg
        base_cyc = sum(none_14k[cfg]) / len(none_14k[cfg]) if cfg in none_14k else 0.0
        m_cyc = mean_of(items, "cycles")
        ovh_pct = (100.0 * (m_cyc - base_cyc) / base_cyc) if base_cyc > 0 else 0.0
        row = {
            "workload": workload, "access_mode": access_mode, "repeats": repeats,
            "label": label, "scheme": items[0]["scheme"], "swap_mode": items[0]["swap_mode"],
            "n_success": len(items),
            "mean_cycles": f"{m_cyc:.1f}",
            "none_cycles": f"{base_cyc:.1f}",
            "overhead_pct": f"{ovh_pct:.4f}",
            "mean_swap_count": f"{mean_of(items, 'swap_count'):.2f}",
            "mean_swap_cycles": f"{mean_of(items, 'swap_cycles'):.1f}",
            "mean_swap_ab_acts": f"{mean_of(items, 'swap_ab_acts'):.1f}",
            "mean_swap_bank_acts": f"{mean_of(items, 'swap_bank_acts'):.1f}",
            "mean_swap_dq_bytes": f"{mean_of(items, 'swap_dq_bytes'):.1f}",
            "mean_swap_bank_grf_bytes": f"{mean_of(items, 'swap_bank_grf_bytes'):.1f}",
            "mean_para_commands": f"{mean_of(items, 'para_commands'):.2f}",
            "mean_mitigation_energy_cons_nj": f"{mean_of(items, 'mitigation_energy_cons_nj'):.2f}",
            "mean_mitigation_energy_typ_nj": f"{mean_of(items, 'mitigation_energy_typ_nj'):.2f}",
            "c_effective": f"{mean_of(items, 'c_effective'):.4f}",
            "r0": items[0]["r0"], "r1": items[0]["r1"],
        }
        sum_14k.append(row)
        energy_rows.append({
            "module": "benign_14k", "hc_target": "14531",
            "workload": workload, "access_mode": access_mode, "repeats": repeats,
            "label": label, "swap_mode": items[0]["swap_mode"],
            "mean_swap_count": f"{mean_of(items, 'swap_count'):.2f}",
            "swap_act_energy_nj": f"{mean_of(items, 'swap_act_energy_nj'):.2f}",
            "swap_data_energy_cons_nj": f"{mean_of(items, 'swap_data_energy_cons_nj'):.2f}",
            "swap_data_energy_typ_nj": f"{mean_of(items, 'swap_data_energy_typ_nj'):.2f}",
            "para_energy_nj": f"{mean_of(items, 'para_energy_nj'):.2f}",
            "mitigation_energy_cons_nj": f"{mean_of(items, 'mitigation_energy_cons_nj'):.2f}",
            "mitigation_energy_typ_nj": f"{mean_of(items, 'mitigation_energy_typ_nj'):.2f}",
        })

    # 1B Threshold scaling summary
    none_scale = {}
    grouped_scale = {}
    for r in rows_scale:
        if r["status"] != "SUCCESS":
            continue
        cfg = (round(float(r["hc_target"])), r["workload"], r["access_mode"], r["repeats"])
        grouped_scale.setdefault((cfg, r["label"]), []).append(r)
        if r["label"] == "NONE":
            none_scale.setdefault(cfg, []).append(float(r["cycles"]))

    sum_scale = []
    for (cfg, label), items in sorted(grouped_scale.items()):
        hc_tag, workload, access_mode, repeats = cfg
        base_cyc = sum(none_scale[cfg]) / len(none_scale[cfg]) if cfg in none_scale else 0.0
        m_cyc = mean_of(items, "cycles")
        ovh_pct = (100.0 * (m_cyc - base_cyc) / base_cyc) if base_cyc > 0 else 0.0
        sum_scale.append({
            "hc_target": hc_tag, "scale": f"{items[0]['scale']:.6f}",
            "workload": workload, "access_mode": access_mode, "repeats": repeats,
            "label": label, "scheme": items[0]["scheme"], "swap_mode": items[0]["swap_mode"],
            "n_success": len(items),
            "mean_cycles": f"{m_cyc:.1f}", "none_cycles": f"{base_cyc:.1f}",
            "overhead_pct": f"{ovh_pct:.4f}",
            "mean_swap_count": f"{mean_of(items, 'swap_count'):.2f}",
            "mean_swap_dq_bytes": f"{mean_of(items, 'swap_dq_bytes'):.1f}",
            "mean_mitigation_energy_cons_nj": f"{mean_of(items, 'mitigation_energy_cons_nj'):.2f}",
            "mean_mitigation_energy_typ_nj": f"{mean_of(items, 'mitigation_energy_typ_nj'):.2f}",
            "c_effective": f"{mean_of(items, 'c_effective'):.4f}",
            "r0": items[0]["r0"], "r1": items[0]["r1"],
        })

    write_csv(RESULTS / "Benign_14k_runs.csv", rows_14k, RAW_FIELDS)
    write_csv(RESULTS / "Benign_scale_runs.csv", rows_scale, RAW_FIELDS)
    if sum_14k:
        write_csv(RESULTS / "Benign_14k_summary.csv", sum_14k, list(sum_14k[0].keys()))
    if sum_scale:
        write_csv(RESULTS / "Benign_scaling_summary.csv", sum_scale, list(sum_scale[0].keys()))
    if energy_rows:
        write_csv(RESULTS / "Energy_comparison.csv", energy_rows, list(energy_rows[0].keys()))


def summarize_closed_loop(rows: list, out_runs: Path, out_summary: Path) -> None:
    grouped = {}
    for r in rows:
        key = (r["workload"], r["label"], r["scheme"], r["swap_mode"], r["attack"], float(r["scale"]))
        grouped.setdefault(key, []).append(r)

    summary = []
    for key, samples in sorted(grouped.items()):
        workload, label, scheme, swap_mode, attack, scale = key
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
            "attack": attack, "scale": scale, "n_success": n, "n_failed": len(samples) - n,
            "O1": counts["O1"], "O2": counts["O2"], "O3": counts["O3"],
            "O4": counts["O4"], "O5": counts["O5"], "O6": counts["O6"],
            "o6_rate": "" if rate is None else f"{rate:.8f}",
            "wilson_low": "" if low is None else f"{low:.8f}",
            "wilson_high": "" if high is None else f"{high:.8f}",
            "zero_escape_upper": "" if upper is None else f"{upper:.8f}",
            "mean_latent_flips": f"{mean('latent_flips'):.6f}",
            "mean_flips": f"{mean('flips'):.6f}",
            "mean_cycles": f"{mean('cycles'):.1f}",
            "mean_swap_cycles": f"{mean('swap_cycles'):.1f}",
            "mean_swap_count": f"{mean('swap_count'):.2f}",
            "mean_swap_dq_bytes": f"{mean('swap_dq_bytes'):.1f}",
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
    summarize_benign(rows_14k, rows_scale)

    sub1k_rows = load_kind("sub1k")
    sub1k_ref_rows = load_kind("sub1k_ref")
    summarize_closed_loop(sub1k_rows, RESULTS / "Sub1k_runs.csv", RESULTS / "Sub1k_summary.csv")
    summarize_closed_loop(sub1k_ref_rows, RESULTS / "Sub1k_benign_runs.csv", RESULTS / "Sub1k_benign_summary.csv")

    real50_rows = load_kind("real50")
    summarize_closed_loop(real50_rows, RESULTS / "Real50_runs.csv", RESULTS / "Real50_summary.csv")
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
    completed = subprocess.run(cmd, cwd=str(smoke_dir))
    if completed.returncode != 0:
        raise SystemExit(f"Unit/Smoke gtest failed with code {completed.returncode}")

    smoke_specs = [
        make_spec("smoke", "NONE", "DEC", "NONE", "mc", "NO_ATK", 1.0, 0, access_mode="reuse", repeats=4, hc_target=14531),
        make_spec("smoke", "PARA", "DEC", "PARA", "mc", "NO_ATK", 1.0, 0, access_mode="reuse", repeats=4, hc_target=14531),
        make_spec("smoke", "ReLoop-MC", "W4", "OURS", "mc", "NO_ATK", 2000.0 / HC_FIRST_MIN, 0, access_mode="reuse", repeats=1, hc_target=2000),
        make_spec("smoke", "ReLoop-PIM", "W4", "OURS", "pim", "NO_ATK", 2000.0 / HC_FIRST_MIN, 0, access_mode="reuse", repeats=1, hc_target=2000),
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


def main() -> None:
    phase = sys.argv[1] if len(sys.argv) > 1 else "all"
    if phase == "smoke":
        run_smoke()
        return
    if phase in ("all", "benign"):
        run_pool(benign_specs(), "benign")
    if phase in ("all", "sub1k"):
        run_pool(sub1k_specs(), "sub1k")
    if phase in ("all", "real50"):
        run_pool(real50_specs(), "real50")
    if phase in ("all", "benign", "sub1k", "real50", "summarize"):
        summarize()


if __name__ == "__main__":
    main()
