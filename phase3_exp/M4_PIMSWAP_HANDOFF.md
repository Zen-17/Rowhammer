# ReLoop-PIM M4 Upgrade & Campaign Handoff Guide

This document is the single-source engineering handoff for the Scheme A M4 upgrade in `phase3_exp/`.
It covers mechanisms, simulator CLI/JSON interfaces, energy accounting, server execution order, output CSV contracts, and preservation rules for downstream plotting/LaTeX/analysis agents.

---

## 1. Preservation Boundaries (Do Not Touch)
- Frozen hardware baselines: `pim-phase1/`, `pim-phase2/`
- Frozen prior campaign artifacts: `phase3_exp/results/m3/`, `phase3_exp/results/m3_clean/`
- Frozen paper draft: `reloop_dsn_latex_framework/`
- All new M4 builds, runs, and CSV outputs live strictly under `phase3_exp/build/`, `phase3_exp/runs/M4_pimswap/`, and `phase3_exp/results/m4_pimswap/`.

---

## 2. Implemented Mechanisms & Modified Files

1. **HBM3 32-bit Pseudo-Channel Config**
   - `phase3_exp/configs/hbm3_x32.ini` (`DEVICE_WIDTH=32`, `BL=8`, `NUM_COLS=256`, `NUM_ROWS=16384`, `NUM_BANKS=16`, `NUM_BANK_GROUPS=4`)
   - `phase3_exp/configs/system_1ch_hbm3_x32.ini` (`JEDEC_DATA_BUS_BITS=32`, 32 B/burst, 32 burst columns = 1 KiB/row, `BL/2 = 4` DQ cycles/burst)

2. **4-Tier HBM2/HBM3 ECC Semantics**
   - `phase3_exp/sim_hooks/stage4_overlay/Phase1Reports.{h,cpp}`
     - `Phase1EccReportMode`: `HBM2_SECDED`, `HBM3_SILENT_CE`, `HBM3_ECS`, `HBM3_ONDIE_SEC`
     - `setEccReportMode(mode, ecsThreshold)` & `ecsAlerts()` (respects `defer_ce_hook_`)
   - `phase3_exp/sim_hooks/stage4_overlay/Bank.{h,cpp}`
     - `setOnDieSecMode(bool)` / `onDieSecMiscorrects()`: Hamming SEC 2-bit silent miscorrection (suppresses UE report and flips syndrome-matched data bit in `Bank::read`)
     - Early-return on `"SWAP_MOV"` and `"REG_REF"` in `Bank::read`/`Bank::write` (no data/parity scrub side effect)
     - HBM3 modes keep read-scrub disabled (`phase1Scrub` off) while preserving swap-time scrubbing when `scrub` is enabled

3. **P0-1 Security Hardening, `REG_REF`, `L2` Fallback, `REACT_B0` Fix**
   - `phase3_exp/sim_hooks/RegionMap.{h,cpp}`
     - **Boundary coupling (`setBoundaryCoupling`)**: region edge row (`off == 0` / `off == regionRows_ - 1`) propagates `since += 1` across boundary in `noteCommand()` and escalates adjacent region to `L1` in `settleWindows()`/`noteCe()`.
     - **Bit-rotated XOR (`setMappingMode("rot_xor" | "xor")`)**: `rotl(offset, log2(n)/2)` before XOR eliminates `(2m, 2m+1)` LSB neighbor preservation with zero extra SRAM while preserving 2-cycle involutions.
     - **In-place refresh baseline (`REG_REF`)**: triggers `takePendingRegRefRows()` billed via `ClosedLoopSession::billRegRef` (`"REG_REF"` read across all 16 banks), resetting disturbance without scrubbing ECC codewords.
     - **`L2` 16-entry exhaustion fallback**: caps active `L2` regions (`l2Exhausted()`) and keeps overflow regions at persistent `L1`.
     - **`REACT_B0` (`REACT-Full`)**: fixed `flush()` handling alongside full-job replay.

4. **Closed-Loop Test Harness & Adversarial `A5`**
   - `phase3_exp/sim_hooks/Phase3ClosedLoopTest.cpp`
     - New CLI flags / env vars:
       - `--ecc-mode <HBM2_SECDED|HBM3_SILENT_CE|HBM3_ECS|HBM3_ONDIE_SEC>` (`PHASE3_ECC_MODE`)
       - `--ecs-threshold <N>` (`PHASE3_ECS_THRESHOLD`)
       - `--mapping-mode <rot_xor|xor>` (`PHASE3_MAPPING_MODE`)
       - `--disable-boundary-coupling` (`PHASE3_DISABLE_BOUNDARY_COUPLING=1`)
       - `--scheme REG_REF`, `--attack A5`
     - Unit tests `#8` (`rot_xor` + boundary coupling), `#9` (`HBM3_ECS` + `HBM3_ONDIE_SEC`), `#10` (`REG_REF`) added to `Phase3ClosedLoop.UnitMechanisms`.

5. **Faithful Monte Carlo Sweep**
   - `phase3_exp/mc/e2_revise.py`
     - Original `write_security(...)` preserved untouched.
     - New `write_faithful_security(..., trials=200, swap_acts=8, workers=16)` runs full `HORIZON` with `allow_early=False, allow_fast=False`.

6. **Stage 1 P0 Hardening & Unified A1 Extensions (`m4_p0_v2`)**
   - **Deterministic Misra-Gries (`k=31`) & Configurable Geometry**: defaults `mg_k=31` (`--mg-k` / `PHASE3_MG_K`, 16 banks x 31 slots x 24 b = `1488 B` for deterministic `f_th = 1/16`), `region_n=64` (`--region-n` / `PHASE3_REGION_N`), `detect_window=1024` (`--detect-window` / `PHASE3_DETECT_WINDOW`).
   - **Channel-Shared `l2_spare_table` & Dirty Bit (`calc_sram_cost.py`)**: `region_map_table` adds `+ 1(dirty)` (`96 b/entry`, `3072 B`); `l2_spare_table` is a channel-shared 16-entry AB-aligned CAM across all 16 banks (`16 * 19 b = 38 B`); total per pseudo-channel SRAM = `4919 B` (`4.80 KiB`).
   - **End-of-Job Dirty-Region Scrub Epilogue**: scrubs dirty regions at job completion (disabled via `--disable-epilogue-scrub` / `PHASE3_DISABLE_EPILOGUE_SCRUB=1`).
   - **Bounded Nested-Fault Replay**: tracks `replay_attempts` and `nested_faults` in closed-loop recovery.
   - **New Ablation Schemes**: `ReLoop-PIM-NoGate` (`OURS-NOGATE`, `--disable-gate` / `PHASE3_DISABLE_GATE=1`) and `Hybrid-Uncoupled` (`HYBRID_UNCOUPLED`, `mapping_mode=xor`, `boundary_coupling=False`, `disable_epilogue_scrub=True`).
   - **Schema Cache Guard (`SCHEMA_VERSION = "m4_p0_v2"`)**: `run_one()` only reuses cached `result.json` when `status == "SUCCESS"`, `schema_version == "m4_p0_v2"`, and all geometry/flag/mode fields match (automatically re-running stale prior-schema cells).

---

## 3. Simulator `result.json` Telemetry Contract

New fields emitted/tracked in `result.json` and `RAW_FIELDS` in addition to existing M3/M4 fields:
- `schema_version` (`"m4_p0_v2"`), `mg_k` (uint), `region_n` (uint), `detect_window` (uint)
- `ecc_mode` (string), `ecs_alerts` (uint64), `ondie_sec_miscorrects` (uint64)
- `mapping_mode` (string), `boundary_coupling` (bool), `l2_exhausted` (bool)
- `reg_ref_count` (uint64), `reg_ref_cycles` (uint64), `reg_ref_bank_acts` (uint64)
- `epilogue_scrub_rows` (uint64), `epilogue_scrub_cycles` (uint64)
- `replay_attempts` (uint64), `nested_faults` (uint64)

### Energy Model (`phase3_exp/scripts/run_m4_pimswap.py`)
Per-run energy (nJ) computed in `compute_energy_nj()`:
- `E_ACT_PRE_NJ = 1.30` nJ/ACT+PRE
- `E_BANK_GRF_PJ_PER_BIT = 0.85` pJ/bit
- `E_TSV_DQ_CONSERVATIVE_PJ_PER_BIT = 3.90` pJ/bit (`E_TSV_DQ_TYPICAL_PJ_PER_BIT = 7.00` pJ/bit)
- `swap_act_energy_nj = swap_bank_acts * 1.30`
- `swap_data_energy_{cons,typ}_nj = (swap_bank_grf_bytes*8*0.85 + swap_dq_bytes*8*{3.90,7.00}) / 1000`
- `para_energy_nj = (para_sb_commands*2 + para_ab_commands*16) * 1.30`
- `reg_ref_energy_nj = reg_ref_bank_acts * 1.30`
- `mitigation_energy_{cons,typ}_nj = swap_act_energy_nj + swap_data_energy_{cons,typ}_nj + para_energy_nj + reg_ref_energy_nj`

---

## 4. Linux Server Execution Runbook

Run from repository root on the Linux build/compute server:

```bash
# 0. Pre-flight Python tests & SRAM hardware cost table
python3 -m unittest -v phase3_exp/tests/test_m4_pimswap.py phase3_exp/tests/test_m2r.py
python3 phase3_exp/mc/calc_sram_cost.py

# 1. Rebuild simulator with Stage 1 P0 overlay hooks
bash phase3_exp/scripts/build_phase3.sh

# 2. Fast smoke verification (13 unit tests + BasicClosedLoopSmoke + 7-cell smoke incl. NoGate & Hybrid-Uncoupled)
python3 phase3_exp/scripts/run_m4_pimswap.py smoke

# 3. Unified A1 campaign inside tmux (re-runs stale non-m4_p0_v2 cached cells automatically)
# M4_WORKERS defaults to cgroup CPU quota - 8 (e.g. 40 on a 48-core quota host);
# lower it further (e.g. M4_WORKERS=36) if host load average is already elevated.
tmux new -s m4_campaign
M4_WORKERS=40 python3 -u phase3_exp/scripts/run_m4_pimswap.py all |& tee phase3_exp/runs/M4_pimswap/campaign.log
```
After `all` completes, always audit every generated `*_summary.csv` to verify `n_failed == 0` (since `run_pool` logs non-`SUCCESS` cells without halting the batch).

Module-by-module execution (all idempotent/resumable via cached `result.json` matching `schema_version="m4_p0_v2"` and config/geometry/flag keys):
- `benign` (592 runs: `benign_14k` `N=5` + `benign_scale` `N=3` + `benign_hbm3_x32` `N=5`)
- `a5_focus` (1200 runs: `W2/DEC` x `A5` x `{NoBC, BC-XOR, BC-RotXOR, NONE}`, `N=100..300`)
- `hbm3_ecc` (3000 runs: `DEC` x `{A1,A3,A5}` x 4 ECC modes x `{NONE, PARA, ReLoop-MC, ReLoop-PIM}`)
- `sub1k` (6550 runs: `W2/DEC` x `{A1,A3,A4}` + `NO_ATK` ref, `N=100..300`, `FIX-A3` `N=30`)
- `real100` (1500 runs: `DEC` x `{A1..A5}` at 14.5K `HC_first`, `N=50..100`)
- `ablations` (2400 runs: `DEC` x `{A1,A3,A5}` x 8 PIM schemes incl. `ReLoop-PIM-NoGate` & `Hybrid-Uncoupled`, `N=100`)
- `sensitivity` (500 runs: `DEC`, `region_n` `{16,64,256}`, `mg_k` `{15,31}`, `detect_window` `{512,1024,2048}`, epilogue scrub ON/OFF under `HBM3_SILENT_CE` on `A5`, `N=50`)
- `e2_faithful` (`E2_faithful_security.csv`, 200 full-horizon trials/cell with `swap_acts=8`)
- `summarize` (re-aggregates all CSVs without running simulator)

For a fast dry-run check of all Python specs on the server:
```bash
M4_QUICK=1 python3 phase3_exp/scripts/run_m4_pimswap.py all
```

---

## 5. Output CSV Contracts (`phase3_exp/results/m4_pimswap/` & `phase3_exp/results/`)

All closed-loop `*_summary.csv` files group by `(workload, label, scheme, swap_mode, attack, scale, device_arch, ecc_mode, mapping_mode, boundary_coupling, mg_k, region_n, detect_window)` and include `mean_epilogue_scrub_rows`, `mean_epilogue_scrub_cycles`, `mean_replay_attempts`, and `mean_nested_faults`.

| File | Description | Key Grouping / Metrics |
|---|---|---|
| `Benign_14k_runs.csv` / `_summary.csv` | Real-14.5K sustained `NO_ATK` overhead (`N=5`) | `overhead_pct`, `mean_swap_dq_bytes`, `mean_reg_ref_cycles`, `mean_epilogue_scrub_*`, `mean_mitigation_energy_{cons,typ}_nj` |
| `Benign_scale_runs.csv` / `Benign_scaling_summary.csv` | `HC_first` sweep (`14531` down to `908`, `N=3`) | Same + `hc_target`, `scale`, `c_effective`, `r0`, `r1` |
| `Benign_hbm3_x32_runs.csv` / `_summary.csv` | HBM3 32-bit PC (`device_arch=HBM3_x32`, `N=5`) | Shows `ReLoop-MC` vs `ReLoop-PIM` bandwidth gap |
| `Energy_comparison.csv` | Per-module energy breakdown | `swap_act_energy_nj`, `swap_data_energy_*`, `para_energy_nj`, `reg_ref_energy_nj`, totals |
| `A5_focus_runs.csv` / `_summary.csv` | P0-1 boundary attack ablation (`N=100..300`) | `O1..O6`, `o6_rate`, `zero_escape_upper`, `mapping_mode`, `boundary_coupling` |
| `HBM3_ecc_runs.csv` / `_summary.csv` | 4-tier ECC comparison across `A1/A3/A5` | `ecc_mode`, `mean_ecs_alerts`, `mean_ondie_sec_miscorrects`, `O6` |
| `Sub1k_runs.csv` / `_summary.csv` (+ `Sub1k_benign_*`) | 1/16 technology scaling security (`N=100..300`) | All 9 schemes (`NONE`, `REACT-Full/Sel`, `REG_REF`, `PARA`, `FIX-MC`, `ADA-MC`, `ReLoop-MC/PIM`) |
| `Real100_runs.csv` / `_summary.csv` | 14.5K attack matrix (`DEC` x `A1..A5`, `N=50..100`) | `O1..O6`, `o6_rate`, `zero_escape_upper`, `mean_effective_throughput` |
| `Ablations_runs.csv` / `_summary.csv` | 8-scheme PIM ablation matrix (`DEC` x `A1/A3/A5`, `N=100`) | Compares `ReLoop-PIM`, `noCE`, `noScrub`, `noEpoch`, `G1.5`, `noDet`, `NoGate`, `Hybrid-Uncoupled` |
| `Sensitivity_runs.csv` / `_summary.csv` | Geometry, detect-window & epilogue-scrub sweeps (`N=50`) | `mg_k`, `region_n`, `detect_window`, `mean_epilogue_scrub_rows`, `O6` |
| `E2_faithful_security.csv` | Full-horizon Monte Carlo (`swap_acts=8`, 200 trials) | `flips`, `p_flip`, `zero_failure_upper`, `censor_reason`, `faithful_mode` |
| `phase3_exp/results/E7_hardware_cost.csv` | Per-PC SRAM hardware cost (`calc_sram_cost.py`) | `region_map_table` (`96 b`), `misra_gries_detector` (`16*31`), `l2_spare_table` (`38 B`), `TOTAL` (`4919 B`) |

---

## 6. Key Pass/Fail Invariants to Check Post-Run
1. `smoke`: `UnitMechanisms` (all 13 sub-tests) and `BasicClosedLoopSmoke` pass; all 7 smoke cells (`NONE`, `REG_REF`, `ReLoop-MC`, `ReLoop-PIM`, `ReLoop-PIM-x32`, `ReLoop-PIM-NoGate`, `Hybrid-Uncoupled`) succeed with `ReLoop-PIM.swap_dq_bytes == 0` and `ReLoop-PIM.swap_cycles < ReLoop-MC.swap_cycles`.
2. `a5_focus`: `ReLoop-PIM-NoBC` fails against `A5` (`O6 > 0`), whereas `ReLoop-PIM-BC-RotXOR` achieves `O6 == 0` across all 300 trials (`zero_escape_upper` = 3/300 = 1.00%).
3. `hbm3_ecc`: `HBM3_ONDIE_SEC` on `NONE`/`PARA` exhibits silent miscorrection (`ondie_sec_miscorrects > 0` / `O6 > 0`), while `HBM3_ECS` triggers alerts (`ecs_alerts > 0`) and `ReLoop-PIM` stays `O6 == 0` across all 4 ECC tiers.
4. `benign_hbm3_x32` vs `benign_14k`: `ReLoop-MC` overhead increases sharply under 32-bit PC (`HBM3_x32`), while `ReLoop-PIM` remains bank-local with `swap_dq_bytes == 0` and >3x swap energy reduction over `ReLoop-MC`.
