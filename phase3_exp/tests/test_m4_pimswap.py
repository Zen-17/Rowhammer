#!/usr/bin/env python3
"""Unit tests for M4 Bank-Local PIM-Swap campaign harness and energy model."""
from __future__ import annotations

import csv
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from phase3_exp.mc.e2_revise import write_faithful_security
from phase3_exp.scripts import run_m4_pimswap as m4


class M4PimSwapTests(unittest.TestCase):
    def test_spec_counts_and_unique_dirs(self) -> None:
        benign = m4.benign_specs()
        a5_focus = m4.a5_focus_specs()
        hbm3_ecc = m4.hbm3_ecc_specs()
        sub1k = m4.sub1k_specs()
        real100 = m4.real100_specs()

        if not m4.QUICK:
            # 1A: 7*8*5 = 280; 1B: 6*2*7*3 = 252; 1C x32: 3*4*5 = 60 -> 592
            self.assertEqual(len(benign), 592)
            # 2 wl * (100 + 100 + 300 + 100) = 1200
            self.assertEqual(len(a5_focus), 1200)
            # 3 atks * 4 ecc_modes * (50 + 50 + 50 + 100) = 3000
            self.assertEqual(len(hbm3_ecc), 3000)
            # 2 wl * ((8*100+300)*2 + (7*100+30+300) + 9*5) = 6550
            self.assertEqual(len(sub1k), 6550)
            # 5 atks * (4*50 + 100) = 1500
            self.assertEqual(len(real100), 1500)

        all_outs = []
        for label, specs in (
            ("benign", benign),
            ("a5_focus", a5_focus),
            ("hbm3_ecc", hbm3_ecc),
            ("sub1k", sub1k),
            ("real100", real100),
        ):
            outs = [s["out"] for s in specs]
            self.assertEqual(len(outs), len(set(outs)), f"duplicate output paths in {label}")
            all_outs.extend(outs)
        self.assertEqual(len(all_outs), len(set(all_outs)))

    def test_hbm3_x32_config_geometry(self) -> None:
        def parse_ini(path: Path) -> dict:
            out = {}
            for line in path.read_text().splitlines():
                line = line.strip()
                if not line or line.startswith(";") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                out[k.strip()] = v.split(";", 1)[0].strip()
            return out

        dev = parse_ini(m4.DEVICE_HBM3_X32)
        sys_cfg = parse_ini(m4.SYSTEM_HBM3_X32)
        dev_w = int(dev["DEVICE_WIDTH"])
        bl = int(dev["BL"])
        num_cols = int(dev["NUM_COLS"])
        bus_bits = int(sys_cfg["JEDEC_DATA_BUS_BITS"])
        self.assertEqual(dev_w, 32)
        self.assertEqual(bl, 8)
        self.assertEqual(num_cols, 256)
        self.assertEqual(bus_bits, 32)
        burst_bytes = (bus_bits // 8) * bl
        burst_cols = num_cols // bl
        self.assertEqual(burst_bytes, 32)
        self.assertEqual(burst_cols, 32)

    def test_energy_model_pim_vs_mc_and_reg_ref(self) -> None:
        mc_raw = {
            "swap_bank_acts": 48,
            "swap_dq_bytes": 65536,
            "swap_bank_grf_bytes": 0,
            "para_sb_commands": 0,
            "para_ab_commands": 0,
            "reg_ref_bank_acts": 0,
        }
        pim_raw = {
            "swap_bank_acts": 144,
            "swap_dq_bytes": 0,
            "swap_bank_grf_bytes": 65536,
            "para_sb_commands": 0,
            "para_ab_commands": 0,
            "reg_ref_bank_acts": 0,
        }
        reg_raw = {
            "swap_bank_acts": 0,
            "swap_dq_bytes": 0,
            "swap_bank_grf_bytes": 0,
            "para_sb_commands": 0,
            "para_ab_commands": 0,
            "reg_ref_bank_acts": 16,
        }
        e_mc = m4.compute_energy_nj(mc_raw)
        e_pim = m4.compute_energy_nj(pim_raw)
        e_reg = m4.compute_energy_nj(reg_raw)

        self.assertGreater(e_mc["swap_data_energy_cons_nj"], 0.0)
        self.assertGreater(e_pim["swap_act_energy_nj"], e_mc["swap_act_energy_nj"])
        self.assertLess(e_pim["mitigation_energy_cons_nj"], e_mc["mitigation_energy_cons_nj"])
        self.assertLess(e_pim["mitigation_energy_typ_nj"], e_mc["mitigation_energy_typ_nj"])
        self.assertAlmostEqual(e_reg["reg_ref_energy_nj"], 16.0 * m4.E_ACT_PRE_NJ)
        self.assertAlmostEqual(e_reg["mitigation_energy_cons_nj"], 16.0 * m4.E_ACT_PRE_NJ)
        self.assertGreater(
            e_mc["mitigation_energy_cons_nj"] / e_pim["mitigation_energy_cons_nj"], 3.0
        )

    def test_e2_faithful_quick(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out_csv = Path(tmp) / "e2_faithful.csv"
            rows = write_faithful_security(
                out_csv, commit="test", trials=2, swap_acts=8, workers=2,
                ns=(64,), cs=(2.0,), gs=(1.1,), attacks=("A1",), schemes=("OURS",),
            )
            self.assertEqual(len(rows), 2)
            with out_csv.open() as handle:
                parsed = list(csv.DictReader(handle))
            ours_row = [r for r in parsed if r["scheme"] == "OURS"][0]
            self.assertEqual(ours_row["flips"], "0")
            self.assertEqual(ours_row["swap_acts"], "8")
            self.assertEqual(ours_row["faithful_mode"], "True")
            self.assertEqual(ours_row["censor_reason"], "REFRESH_HORIZON")

    def test_summarize_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            runs = tmp_path / "runs"
            res = tmp_path / "results"
            old_runs, old_res = m4.RUNS, m4.RESULTS
            try:
                m4.RUNS, m4.RESULTS = runs, res
                samples = [
                    m4.make_spec("benign_14k", "NONE", "DEC", "NONE", "mc", "NO_ATK", 1.0, 0, access_mode="reuse", repeats=4, hc_target=14531),
                    m4.make_spec("benign_14k", "ReLoop-MC", "DEC", "OURS", "mc", "NO_ATK", 1.0, 0, access_mode="reuse", repeats=4, hc_target=14531),
                    m4.make_spec("benign_14k", "ReLoop-PIM", "DEC", "OURS", "pim", "NO_ATK", 1.0, 0, access_mode="reuse", repeats=4, hc_target=14531),
                    m4.make_spec("benign_hbm3_x32", "NONE", "DEC", "NONE", "mc", "NO_ATK", 1.0, 0, access_mode="reuse", repeats=4, hc_target=14531, ecc_mode="HBM3_ECS", device_arch="HBM3_x32"),
                    m4.make_spec("benign_hbm3_x32", "REG_REF", "DEC", "REG_REF", "mc", "NO_ATK", 1.0, 0, access_mode="reuse", repeats=4, hc_target=14531, ecc_mode="HBM3_ECS", device_arch="HBM3_x32"),
                    m4.make_spec("a5_focus", "ReLoop-PIM-BC-RotXOR", "DEC", "OURS", "pim", "A5", 1.0 / 16.0, 0, ecc_mode="HBM2_SECDED", mapping_mode="rot_xor", boundary_coupling=True),
                    m4.make_spec("hbm3_ecc", "ReLoop-PIM", "DEC", "OURS", "pim", "A1", 1.0 / 16.0, 0, ecc_mode="HBM3_ONDIE_SEC", mapping_mode="rot_xor", boundary_coupling=True),
                ]
                for spec in samples:
                    label = spec["label"]
                    swap_mode = spec["swap_mode"]
                    if label == "NONE":
                        cyc, dq, grf, acts, rr_acts, rr_cnt = 100000, 0, 0, 0, 0, 0
                    elif label == "REG_REF":
                        cyc, dq, grf, acts, rr_acts, rr_cnt = 104000, 0, 0, 0, 32, 2
                    elif swap_mode == "mc":
                        cyc, dq, grf, acts, rr_acts, rr_cnt = 110000, 131072, 0, 96, 0, 0
                    else:
                        cyc, dq, grf, acts, rr_acts, rr_cnt = 102000, 0, 131072, 288, 0, 0
                    out_dir = Path(spec["out"])
                    out_dir.mkdir(parents=True, exist_ok=True)
                    (out_dir / "result.json").write_text(json.dumps({
                        **spec,
                        "status": "SUCCESS",
                        "cycles": cyc,
                        "useful_pim_items": 1000,
                        "pim_items": 1000,
                        "flips": 0,
                        "latent_flips": 0,
                        "bit_exact": True,
                        "replayed": False,
                        "withheld": False,
                        "recovery_failed": False,
                        "swap_cycles": 0 if label in ("NONE", "REG_REF") else cyc - 100000,
                        "swap_count": 0 if label in ("NONE", "REG_REF") else 2,
                        "swap_ab_acts": acts // 8,
                        "swap_bank_acts": acts,
                        "swap_dq_bytes": dq,
                        "swap_bank_grf_bytes": grf,
                        "para_commands": 0,
                        "para_sb_commands": 0,
                        "para_ab_commands": 0,
                        "reg_ref_count": rr_cnt,
                        "reg_ref_cycles": rr_acts * 10,
                        "reg_ref_bank_acts": rr_acts,
                        "ecs_alerts": 1 if spec["ecc_mode"] == "HBM3_ECS" else 0,
                        "ondie_sec_miscorrects": 0,
                        "l2_exhausted": False,
                        "total_bank_acts": 1000 + acts + rr_acts,
                        "c_effective": 2.0024 if swap_mode == "pim" else 2.0,
                        "r0": 1393 if swap_mode == "pim" else 1395,
                        "r1": 103,
                    }))
                m4.summarize()
                for fname in (
                    "Benign_14k_summary.csv",
                    "Benign_hbm3_x32_summary.csv",
                    "Energy_comparison.csv",
                    "A5_focus_summary.csv",
                    "HBM3_ecc_summary.csv",
                ):
                    self.assertTrue((res / fname).is_file(), f"missing {fname}")
                text = (res / "Benign_14k_summary.csv").read_text()
                self.assertIn("ReLoop-PIM", text)
                self.assertIn("2.0000", text)
                self.assertIn("10.0000", text)
                energy_text = (res / "Energy_comparison.csv").read_text()
                self.assertIn("reg_ref_energy_nj", energy_text)
                self.assertIn("41.60", energy_text)
            finally:
                m4.RUNS, m4.RESULTS = old_runs, old_res


if __name__ == "__main__":
    unittest.main()
