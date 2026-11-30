#!/usr/bin/env python3
"""Unit tests for M4 Bank-Local PIM-Swap campaign harness and energy model."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from phase3_exp.scripts import run_m4_pimswap as m4


class M4PimSwapTests(unittest.TestCase):
    def test_spec_counts_and_unique_dirs(self) -> None:
        benign = m4.benign_specs()
        sub1k = m4.sub1k_specs()
        real50 = m4.real50_specs()

        if not m4.QUICK:
            # 1A: 7 configs x 7 variants x 3 reps = 147; 1B: 6 hc x 2 wl x 6 variants x 2 reps = 144 -> 291
            self.assertEqual(len(benign), 291)
            # 2 wl x (3 atks x 420 - 30 FIX-A3 + 8 ref x 4) = 2 * ((3 * 420 - 30) + 32) -> check exact:
            # Per wl per atk (A1/A4): 50*6 + 100 = 400 -> wait: NONE,REACT-Full,REACT-Sel,PARA,FIX-MC,ADA-MC,ReLoop-MC = 7x50 + 100 = 450!
            # A3: 450 - 30 (FIX-MC=20) = 420. Per wl attacks = 450 + 420 + 450 = 1320; + 32 ref = 1352 -> x2 = 2704
            self.assertEqual(len(sub1k), 2704)
            # 4 atks x 4 variants x 50 = 800
            self.assertEqual(len(real50), 800)

        for label, specs in (("benign", benign), ("sub1k", sub1k), ("real50", real50)):
            outs = [s["out"] for s in specs]
            self.assertEqual(len(outs), len(set(outs)), f"duplicate output paths in {label}")

    def test_energy_model_pim_vs_mc(self) -> None:
        mc_raw = {
            "swap_bank_acts": 48,
            "swap_dq_bytes": 65536,
            "swap_bank_grf_bytes": 0,
            "para_sb_commands": 0,
            "para_ab_commands": 0,
        }
        pim_raw = {
            "swap_bank_acts": 144,
            "swap_dq_bytes": 0,
            "swap_bank_grf_bytes": 65536,
            "para_sb_commands": 0,
            "para_ab_commands": 0,
        }
        e_mc = m4.compute_energy_nj(mc_raw)
        e_pim = m4.compute_energy_nj(pim_raw)

        self.assertGreater(e_mc["swap_data_energy_cons_nj"], 0.0)
        self.assertGreater(e_pim["swap_act_energy_nj"], e_mc["swap_act_energy_nj"])
        self.assertLess(e_pim["mitigation_energy_cons_nj"], e_mc["mitigation_energy_cons_nj"])
        self.assertLess(e_pim["mitigation_energy_typ_nj"], e_mc["mitigation_energy_typ_nj"])

        # ReLoop-PIM reduces per-swap energy by > 3x even conservatively
        self.assertGreater(
            e_mc["mitigation_energy_cons_nj"] / e_pim["mitigation_energy_cons_nj"], 3.0
        )

    def test_summarize_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            runs = tmp_path / "runs"
            res = tmp_path / "results"
            old_runs, old_res = m4.RUNS, m4.RESULTS
            try:
                m4.RUNS, m4.RESULTS = runs, res
                for label, swap_mode, cyc, dq, grf, acts in (
                    ("NONE", "mc", 100000, 0, 0, 0),
                    ("ReLoop-MC", "mc", 110000, 131072, 0, 96),
                    ("ReLoop-PIM", "pim", 102000, 0, 131072, 288),
                ):
                    spec = m4.make_spec(
                        "benign_14k", label, "DEC",
                        "NONE" if label == "NONE" else "OURS",
                        swap_mode, "NO_ATK", 1.0, 0, access_mode="reuse", repeats=4, hc_target=14531,
                    )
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
                        "swap_cycles": cyc - 100000,
                        "swap_count": 0 if label == "NONE" else 2,
                        "swap_ab_acts": acts // 8,
                        "swap_bank_acts": acts,
                        "swap_dq_bytes": dq,
                        "swap_bank_grf_bytes": grf,
                        "para_commands": 0,
                        "para_sb_commands": 0,
                        "para_ab_commands": 0,
                        "total_bank_acts": 1000 + acts,
                        "c_effective": 2.0024 if swap_mode == "pim" else 2.0,
                        "r0": 1393 if swap_mode == "pim" else 1395,
                        "r1": 103,
                    }))
                m4.summarize()
                self.assertTrue((res / "Benign_14k_summary.csv").is_file())
                self.assertTrue((res / "Energy_comparison.csv").is_file())
                text = (res / "Benign_14k_summary.csv").read_text()
                self.assertIn("ReLoop-PIM", text)
                self.assertIn("2.0000", text)
                self.assertIn("10.0000", text)
            finally:
                m4.RUNS, m4.RESULTS = old_runs, old_res


if __name__ == "__main__":
    unittest.main()
