#!/usr/bin/env python3
"""Unit tests for M4 Bank-Local PIM-Swap campaign harness and energy model."""
from __future__ import annotations

import csv
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from phase3_exp.mc import calc_sram_cost
from phase3_exp.mc.e2_revise import write_faithful_security
from phase3_exp.scripts import run_m4_pimswap as m4


class M4PimSwapTests(unittest.TestCase):
    def test_spec_counts_and_unique_dirs(self) -> None:
        benign = m4.benign_specs()
        a5_focus = m4.a5_focus_specs()
        hbm3_ecc = m4.hbm3_ecc_specs()
        sub1k = m4.sub1k_specs()
        real100 = m4.real100_specs()
        ablations = m4.ablations_specs()
        sensitivity = m4.sensitivity_specs()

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
            # 3 atks * 8 schemes * 100 = 2400
            self.assertEqual(len(ablations), 2400)
            # 50 * (3 region_n + 2 mg_k + 3 detect_window + 2 epilogue) = 500
            self.assertEqual(len(sensitivity), 500)
        else:
            self.assertEqual(len(ablations), 48)
            self.assertEqual(len(sensitivity), 20)

        all_outs = []
        for label, specs in (
            ("benign", benign),
            ("a5_focus", a5_focus),
            ("hbm3_ecc", hbm3_ecc),
            ("sub1k", sub1k),
            ("real100", real100),
            ("ablations", ablations),
            ("sensitivity", sensitivity),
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
                    m4.make_spec("ablations", "ReLoop-PIM-NoGate", "DEC", "OURS-NOGATE", "pim", "A1", 1.0 / 16.0, 0, disable_gate=True),
                    m4.make_spec("ablations", "Hybrid-Uncoupled", "DEC", "HYBRID_UNCOUPLED", "pim", "A1", 1.0 / 16.0, 0, mapping_mode="xor", boundary_coupling=False, disable_epilogue_scrub=True),
                    m4.make_spec("sensitivity", "Sens-N16", "DEC", "OURS", "pim", "A3", 1.0 / 16.0, 0, mg_k=31, region_n=16, detect_window=1024, folder_tag="sweep_rn"),
                    m4.make_spec("sensitivity", "Sens-EpiON", "DEC", "OURS", "pim", "A5", 1.0 / 16.0, 0, ecc_mode="HBM3_SILENT_CE", mg_k=31, region_n=64, detect_window=1024, disable_epilogue_scrub=False, folder_tag="sweep_epi"),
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
                        "schema_version": m4.SCHEMA_VERSION,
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
                        "epilogue_scrub_rows": 0 if spec.get("disable_epilogue_scrub") else 4,
                        "epilogue_scrub_cycles": 0 if spec.get("disable_epilogue_scrub") else 120,
                        "replay_attempts": 1 if spec["kind"] == "ablations" else 0,
                        "nested_faults": 0,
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
                    "Ablations_summary.csv",
                    "Sensitivity_summary.csv",
                ):
                    self.assertTrue((res / fname).is_file(), f"missing {fname}")
                text = (res / "Benign_14k_summary.csv").read_text()
                self.assertIn("ReLoop-PIM", text)
                self.assertIn("mean_epilogue_scrub_rows", text)
                self.assertIn("mean_epilogue_scrub_cycles", text)
                self.assertIn("2.0000", text)
                self.assertIn("10.0000", text)
                energy_text = (res / "Energy_comparison.csv").read_text()
                self.assertIn("reg_ref_energy_nj", energy_text)
                self.assertIn("41.60", energy_text)
                with (res / "Ablations_summary.csv").open() as handle:
                    abl_rows = list(csv.DictReader(handle))
                self.assertEqual({r["label"] for r in abl_rows}, {"ReLoop-PIM-NoGate", "Hybrid-Uncoupled"})
                self.assertIn("mean_replay_attempts", abl_rows[0])
                self.assertIn("mean_nested_faults", abl_rows[0])
                with (res / "Sensitivity_summary.csv").open() as handle:
                    sens_rows = list(csv.DictReader(handle))
                self.assertEqual({r["label"] for r in sens_rows}, {"Sens-N16", "Sens-EpiON"})
                n16 = [r for r in sens_rows if r["label"] == "Sens-N16"][0]
                self.assertEqual(n16["region_n"], "16")
                self.assertEqual(n16["mg_k"], "31")
                self.assertEqual(n16["detect_window"], "1024")
            finally:
                m4.RUNS, m4.RESULTS = old_runs, old_res

    def test_run_one_schema_cache_invalidation_and_flags(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            old_runs = m4.RUNS
            try:
                m4.RUNS = tmp_path / "runs"
                spec = m4.make_spec(
                    "ablations", "ReLoop-PIM-NoGate", "DEC", "OURS-NOGATE", "pim", "A1",
                    m4.SCALE_SUB1K, 0, mg_k=31, region_n=64, detect_window=1024,
                    disable_gate=True, disable_epilogue_scrub=True,
                )
                out_dir = Path(spec["out"])
                out_dir.mkdir(parents=True, exist_ok=True)
                result_path = out_dir / "result.json"
                # Stale result without current schema_version must trigger re-run.
                result_path.write_text(json.dumps({
                    **spec,
                    "schema_version": "m4_v1_stale",
                    "status": "SUCCESS",
                    "cycles": 123,
                }))

                captured = {}

                def fake_run(cmd, cwd, env, stdout, stderr, timeout):
                    captured["cmd"] = cmd
                    captured["env"] = env
                    result_path.write_text(json.dumps({
                        "status": "SUCCESS",
                        "cycles": 456,
                        "swap_mode": spec["swap_mode"],
                        "access_mode": spec["access_mode"],
                        "repeats": spec["repeats"],
                        "ecc_mode": spec["ecc_mode"],
                        "mapping_mode": spec["mapping_mode"],
                        "boundary_coupling": spec["boundary_coupling"],
                    }))
                    return mock.MagicMock(returncode=0)

                with mock.patch.object(m4.subprocess, "run", side_effect=fake_run) as mocked:
                    res1 = m4.run_one(spec)
                    self.assertEqual(mocked.call_count, 1)
                    self.assertEqual(res1["cycles"], 456)
                    self.assertEqual(res1["schema_version"], m4.SCHEMA_VERSION)
                    self.assertIn("--mg-k", captured["cmd"])
                    self.assertIn("--region-n", captured["cmd"])
                    self.assertIn("--detect-window", captured["cmd"])
                    self.assertIn("--disable-gate", captured["cmd"])
                    self.assertIn("--disable-epilogue-scrub", captured["cmd"])
                    self.assertEqual(captured["env"]["PHASE3_MG_K"], "31")
                    self.assertEqual(captured["env"]["PHASE3_REGION_N"], "64")
                    self.assertEqual(captured["env"]["PHASE3_DETECT_WINDOW"], "1024")
                    self.assertEqual(captured["env"]["PHASE3_DISABLE_GATE"], "1")
                    self.assertEqual(captured["env"]["PHASE3_DISABLE_EPILOGUE_SCRUB"], "1")

                    # Now schema_version matches m4_p0_v2, so cache should be reused without calling sim.
                    res2 = m4.run_one(spec)
                    self.assertEqual(mocked.call_count, 1)
                    self.assertEqual(res2["cycles"], 456)
            finally:
                m4.RUNS = old_runs

    def test_sram_cost_model(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            old_dir = calc_sram_cost.RESULTS_DIR
            try:
                calc_sram_cost.RESULTS_DIR = Path(tmp)
                summary = calc_sram_cost.compute_sram_cost()
            finally:
                calc_sram_cost.RESULTS_DIR = old_dir

        by_name = {c["component"]: c for c in summary["components"]}
        self.assertEqual(by_name["region_map_table"]["bits_per_entry"], 96)
        self.assertIn("1(dirty)", by_name["region_map_table"]["formula"])
        self.assertEqual(by_name["region_map_table"]["total_bytes"], 3072)
        self.assertEqual(by_name["misra_gries_detector"]["entries"], 16 * 31)
        self.assertEqual(by_name["misra_gries_detector"]["bits_per_entry"], 24)
        self.assertEqual(by_name["misra_gries_detector"]["total_bytes"], 1488)
        self.assertEqual(by_name["l2_spare_table"]["entries"], 16)
        self.assertEqual(by_name["l2_spare_table"]["total_bytes"], 38)
        self.assertIn("Channel-shared 16-entry AB-aligned", by_name["l2_spare_table"]["notes"])
        self.assertEqual(summary["total_bytes"], 3072 + 1488 + 38 + 321)


if __name__ == "__main__":
    unittest.main()
