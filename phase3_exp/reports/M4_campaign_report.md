# M4 Bank-Local PIM-Swap 实验报告

更新时间：2026-12-03 01:45 UTC。全量 `all` 和补跑都已结束。原先被 OOM 杀掉的 61 个 FIX-MC cell 现已全部 SUCCESS。`m4_rerun` 会话已退出，`SUB1K_EXIT:0`，`REAL100_EXIT:0`。

| 阶段 | 状态 | 结论 |
|---|---|---|
| G0 Git 与环境 | PASS | `main` 快进到 `73e72b3`；smoke 软链接已删除 |
| G1 Python 单元测试 | PASS | 6/6，2.256 s |
| G2 仿真器编译 | PASS | 第二次编译 `PHASE3_BUILD_OK`。第一次失败见下方说明 |
| G3 C++ 测试与 smoke | PASS | `UnitMechanisms` 通过；smoke 5/5，`SMOKE_OK` |
| G4 全量实验 | PASS | `all` 加 `m4_rerun` 后，预期 cell 均有 SUCCESS。补跑日志无 FAILED |
| G5 数据审计 | PARTIAL | 汇总 CSV 已生成，但 OOM cell 未进入 CSV，`n_failed` 仍为 0 |
| G6 本报告 | PARTIAL | 门禁和启动状态已更新；全量对比尚未产生 |

当前状态：

- 会话 `m4_campaign` 已结束，没有残留 `sim` 进程。日志 `phase3_exp/runs/M4_pimswap/campaign.log`，`CAMPAIGN_EXIT:0`
- 运行窗口：2026-12-02 07:29:57Z 到约 12:23Z。`M4_WORKERS=36`
- 模块完成行：benign 592/592，a5_focus 1200/1200，hbm3_ecc 3000/3000，sub1k 6550/6550，real100 1500/1500，e2_faithful 880 行
- 日志里的 FAILED 共 61 行，都没有 `result.json`：sub1k FIX-MC A3 为 W2 24/30、DEC 24/30；real100 FIX-MC A2 为 13/50。`dmesg` 显示这些 `sim` 被 cgroup OOM killer 杀掉，日志停在 `[ RUN ] Phase3ClosedLoop.Cell`
- 汇总 CSV 只收录有 `result.json` 的 SUCCESS 行，所以 FIX-MC A3 写成 `n_success=6, n_failed=0`，FIX-MC A2 写成 `n_success=37, n_failed=0`。这不是 0 失败

## 1. Git

- 仓库：`/opt/data/data/workspace-dynamic/Rowhammer`
- 分支：`main`
- 远程 HEAD：`73e72b39aa10d3e60e1f2a5338b1be0173e1ea89`（`73e72b3 Update Phase 3`）
- 第一次拉取 GnuTLS 中断，重试 `git pull --ff-only origin main` 成功，`338ea9a..73e72b3`
- 软链接 `phase3_exp/runs/M4_pimswap/smoke/pim-phase1` 和 `smoke/phase3_exp` 已删除。删除后目录里只剩 `closed_loop_smoke.json`
- 远程：`https://github.com/Zen-17/Rowhammer.git`
- 未使用 `git reset --hard` 或 `git clean -fd`。未改机制、锁定参数、故障模型、ECC 模型或基线。唯一的本地改动是上面的两处构造初始化。

## 2. 服务器与并发

- 逻辑 CPU：`nproc` = 112
- cgroup CPU 配额：`cpu.cfs_quota_us / cpu.cfs_period_us` = `4800000 / 100000`，即 48 核
- cgroup 内存上限：`214748364800` 字节，即 200 GiB
- `free -h`：503 GiB 总量，检查时约 474 GiB available
- 磁盘 `/opt/data/data`：约 869T 可用
- 检查时 load average 约 105。主要来自 IDE 的 `rg --files` 和 `git status -z -uall`，不是 M4 实验进程
- 实际实验并发：**0**。没有 `m4_campaign` tmux 会话，也没有 `run_m4_pimswap.py` 进程
- 若 G3 通过后再启动，并发不能取 64 或 96。配额只有 48 核，计划值是 `M4_WORKERS=40`。该计划没有执行

## 3. Python 单元测试

命令：

```bash
python3 -m unittest -v phase3_exp/tests/test_m4_pimswap.py phase3_exp/tests/test_m2r.py
```

日志：`phase3_exp/runs/M4_pimswap/python_unittest.log`

- 总数 6，通过 6，失败 0，跳过 0，耗时 2.335 s，退出码 0
- M4 新增 5 项通过：`test_e2_faithful_quick`、`test_energy_model_pim_vs_mc_and_reg_ref`、`test_hbm3_x32_config_geometry`、`test_spec_counts_and_unique_dirs`、`test_summarize_roundtrip`
- M2R 回归 1 项通过：`test_none_can_flip_and_fix_stays_censored`
- 规格数量测试锁定的正式单元数：benign 592，a5_focus 1200，hbm3_ecc 3000，sub1k 6550，real100 1500

## 4. 编译

命令：`bash phase3_exp/scripts/build_phase3.sh`

日志：`phase3_exp/runs/M4_pimswap/build_phase3.log`。退出码 0。末行：

```text
PHASE3_BUILD_OK /opt/data/data/workspace-dynamic/Rowhammer/phase3_exp/build/simulator/sim
```

- 日志首行 `PHASE3_STAGE4_HOOKS_OK`，overlay 已应用到 `phase3_exp/build/simulator/src`
- 编译树中的 `PIMRank.cpp`、`Phase1Feeder.cpp`、`Phase3ClosedLoopTest.cpp` 含 `PIM_SWAP_RD`、`PIM_SWAP_WB_A`、`PIM_SWAP_WB_B` 和 `swap_dq_bytes`
- 二进制：`phase3_exp/build/simulator/sim`，49172992 字节，时间戳 2026-12-02 06:47。实验脚本的 `SIM` 指向这个路径
- 编译成功，无 error。警告来自既有测试代码，包括 `Phase2E2ETestCases.cpp` 的未处理枚举、`Phase3ClosedLoopTest.cpp:2756` 的 dangling-else、以及未使用函数。没有新增的编译失败

## 5. Smoke 验收：FAIL

官方入口两次都执行了，现场保留。

| 运行 | 日志 | 结果 |
|---|---|---|
| 第 1 次 | `phase3_exp/runs/M4_pimswap/smoke.log` | gtest 退出码 1。两个测试都抛出 `cannot resolve device ini from relative fallbacks` |
| 第 2 次 | `phase3_exp/runs/M4_pimswap/smoke_rerun.log` | gtest 退出码 1。`UnitMechanisms` 失败，`BasicClosedLoopSmoke` 通过。脚本随后退出，5 个 harness cell 没有启动 |

### 5.1 第一次失败是工作目录，不是机制

`run_smoke()` 把 gtest 的 cwd 设为 `phase3_exp/runs/M4_pimswap/smoke`。`resolveDeviceIni("")` 只查找相对路径 `../../pim-phase1/...`、`../pim-phase1/...` 和 `pim-phase1/...`，从该目录都到不了仓库根。为让官方入口继续执行，只在该 smoke 目录内加了两个符号链接，指向仓库里的原始 ini，没有改 ini 内容：

- `smoke/pim-phase1` → `../../../../pim-phase1`
- `smoke/phase3_exp` → `../../../../phase3_exp`

### 5.2 UnitMechanisms：FAIL

gtest 只有 1 个 `UnitMechanisms` 用例，内部按源码注释有 10 个子测试。异常出现在子测试 4，子测试 5–10 没有执行。

异常：

```text
Phase1Storage key not initialized: ch=0,rank=0,bank=0,row=5,burst_col=0,cw=0
```

原因：

1. 子测试 3 创建 `ClosedLoopSession`，方案为 `OURS`，进程内装上了全局 `phase3PhysicalRow` hook。
2. 子测试 4 的 `BusPacket` 使用无 tag 构造函数，`tag` 为空字符串。
3. `phase3IsLogicalDataTag("")` 返回 true。`Bank::write` 因此把数据写到 `phase3PhysicalRow(bank, 5)`，而不是 row 5。
4. 紧接着的 `injectRawDataBit(5, 0, 3)` 按未映射的 row 5 查 storage，key 不存在，抛异常。

异常前没有打印 `EXPECT` 失败。这只说明子测试 1–3 没有走到失败断言；它们不是独立 gtest，不能单独记为 PASS。子测试 7（Bank-Local PIM-Swap 与 16-bank MC 的 ACT、GRF、DQ 记账）没有运行。子测试 5、6、8、9、10 也没有运行。

### 5.3 BasicClosedLoopSmoke：断言通过，但不能代替全量实验

`Phase3ClosedLoop.BasicClosedLoopSmoke` 耗时 152751 ms，gtest 记为 OK。结果文件：

`phase3_exp/runs/M4_pimswap/smoke/closed_loop_smoke.json`

| 字段 | 实测值 |
|---|---|
| `clean_none_exact` / `clean_ours_exact` / `clean_bad_epoch_exact` | true / true / true |
| `none_a1_escapes` | 3 |
| `ours_swap_cycles_5seeds` | 2178544 |
| `fix_swap_cycles_5seeds` | 4063056 |
| `epoch_race_ours_recovery` / `epoch_race_ours_exact` | `SELECTIVE_RECOVERED` / true |
| `epoch_race_bad_recovery` / `epoch_race_bad_exact` | `SOURCE_REPAIRED_ONLY` / false |
| `mc_a1_swap_cycles` | 11607957 |
| `pim_a1_swap_cycles` | 5757325 |
| `pim_a1_swap_dq_bytes` | 0 |

这是 smoke 内部一次 scale=0.0625 的 DEC/A1 闭环比较：PIM 的 `swap_dq_bytes` 为 0，且 PIM swap cycles 小于 MC。5 个种子上 OURS 的 swap cycles 小于 FIX。这些数字只属于这一次 smoke，不是 benign、sub1k 或 real100。

### 5.4 未执行的 harness

脚本在 gtest 失败后抛出 `SystemExit`，以下 5 个 cell 没有 `result.json`：

- NONE / DEC / NO_ATK
- REG_REF / DEC / NO_ATK
- ReLoop-MC / W4 / hc_target 2000
- ReLoop-PIM / W4 / hc_target 2000
- ReLoop-PIM-x32 / DEC / HBM3_ECS

因此脚本自己的 `pim_dq==0 且 pim_swap_cycles < mc_swap_cycles` 门槛没有在 harness cell 上执行。`phase3_exp/results/m4_pimswap/` 下 `result.json` 数量为 0。

## 6. 正式实验：未运行

入口审计（`phase3_exp/scripts/run_m4_pimswap.py`）：

- 实际子命令是 `smoke`、`benign`、`a5_focus`、`hbm3_ecc`、`sub1k`、`real100`、`e2_faithful`、`summarize`、`all`
- 没有 `real50`。真实阈值模块叫 `real100`：DEC × A1–A5；NONE、REACT-Sel、FIX-MC、REG_REF 各 N=50，ReLoop-PIM 为 N=100。real100 不含 ReLoop-MC
- `all` 串行覆盖 benign、a5_focus、hbm3_ecc、sub1k（含 sub1k_ref）、real100、e2_faithful，最后 summarize。它已经覆盖用户所说的 benign、sub1k 和 real 模块，并额外包含 a5_focus、hbm3_ecc、e2_faithful。按任务要求只应启动一次 `all`，不能再并行启动三个独立模块
- 断点续跑只接受已有 `result.json` 且 `status==SUCCESS`，并核对 swap_mode、access_mode、repeats、ecc_mode、mapping_mode、boundary_coupling、device_arch。当前没有可复用结果
- `run_pool` 遇到非 SUCCESS 只打印，不让进程失败；`all` 会继续后续模块。正式运行时不能把进程退出码 0 当作全部 cell 成功
- 预期 DRAMSim cell 数（`M4_QUICK` 未设置）：592 + 1200 + 3000 + 6550 + 1500 = 12842，另加 e2_faithful 的 Monte Carlo（trials=200）。这些都没有开始

完成情况：

| 模块 | 预期 cell | 已完成 | 状态 |
|---|---:|---:|---|
| benign（14k + scale + hbm3_x32） | 592 | 0 | PENDING |
| a5_focus | 1200 | 0 | PENDING |
| hbm3_ecc | 3000 | 0 | PENDING |
| sub1k + sub1k_ref | 6550 | 0 | PENDING |
| real100 | 1500 | 0 | PENDING |
| e2_faithful | trials=200 | 0 | PENDING |

没有 campaign 日志。没有 tmux 会话名、pid 或已完成实验数，因为进程没有创建。

## 7. 配置与结果索引

代码版本：`338ea9a7241e00d665ee035e15cf61d6b7978387`。种子基数 `SIM_BASE=20261122`。`HC_FIRST_MIN=14531`。`PARA_P_14K=0.01171875`。`SCALE_SUB1K=1/16`。这些是脚本常量，本次没有修改。

已有文件：

- `phase3_exp/runs/M4_pimswap/build_phase3.log`
- `phase3_exp/runs/M4_pimswap/python_unittest.log`
- `phase3_exp/runs/M4_pimswap/smoke.log`
- `phase3_exp/runs/M4_pimswap/smoke_rerun.log`
- `phase3_exp/runs/M4_pimswap/smoke/closed_loop_smoke.json`
- `phase3_exp/build/simulator/sim`

`phase3_exp/results/m4_pimswap/` 中没有 runs/summary CSV，也没有 `E2_faithful_security.csv`。

## 8. ReLoop-PIM 与 ReLoop-MC

全量对比：**未测量**。没有 benign、sub1k、hbm3_ecc 或 real100 的结果。

smoke 闭环里唯一一对实测 swap 周期（DEC、A1、scale 0.0625，一次，不是 N 次重复）：

- ReLoop-MC：`11607957` cycles
- ReLoop-PIM：`5757325` cycles
- PIM `swap_dq_bytes`：`0`
- 外部总线字节在 MC 一侧、ACT 数、扰动变化、良性开销、能量：smoke JSON **未记录**，标为未测量

real100 的规格本身没有 ReLoop-MC。即便以后跑完，该模块也不能单独提供 PIM 对 MC 的对比；可比对的模块是 benign、hbm3_ecc 和 sub1k。

## 9. 完整性与公平性

- 正式实验完整性：不适用。预期 12842 个 DRAMSim cell，实际 0
- 没有空结果、NaN 或重复 cell，因为没有正式结果
- smoke JSON 与本次 HEAD 对应，但不能和以后另一个 commit 的 cell 混在一起统计
- 基线公平性无法在正式矩阵上检查。smoke 中 PIM 与 MC 使用同一 `BasicClosedLoopSmoke` 路径、同一 A1 和同一 scale；这只证明这一次 smoke 的比较条件一致

## 10. 异常与可信性

1. 官方 smoke cwd 找不到 device ini。符号链接只解决查找，没有改变器件参数。脚本本身仍依赖 cwd，换目录会再次失败。
2. `UnitMechanisms` 子测试 4 因空 tag 被当成逻辑地址、又叠加上一次 session 留下的全局物理映射而中断。Bank-Local 记账子测试没有执行。这是机制正确性门禁失败，不是采样噪声。
3. `BasicClosedLoopSmoke` 的 PIM/MC 数字来自完整闭环，和子测试 4 的直接 `Bank::write` 不是同一条调用路径。不能用 smoke JSON 声明子测试 7 已通过。
4. `all` 不会因单个 cell 失败而停止。这次还没有触发该问题。
5. 机器 load 约 105，高于 48 核配额。即便修复 G3，也不应在该负载下直接开 40 个 worker。

## 11. 尚未完成

- 修复或判定 `UnitMechanisms` 子测试 4 的空 tag / 全局 mapping hook 问题，并重新跑通全部 10 个子测试
- 跑完 5 个 smoke harness cell，核对其 `result.json`
- 在 G3 真正通过之后，用一个 tmux 会话 `m4_campaign` 只启动一次 `all`
- G5 完整性、基线公平性和论文数字审计
- 用正式 CSV 重写第 6–8 节

未删除任何结果。未启动第二份实验。

## 12. 现有数据能支持与不能支持的结论

能支持，且仅限于 `BasicClosedLoopSmoke` 这一次运行：

- 无攻击时 NONE、OURS、OURS-EPOCH 的 `bitExact` 为 true
- 5 个 A1 种子中 NONE 有 3 次非 bit-exact
- 这 5 个种子的 OURS swap cycles 合计低于 FIX
- epoch-race 中 OURS 为 `SELECTIVE_RECOVERED` 且 bit-exact；OURS-EPOCH 为 `SOURCE_REPAIRED_ONLY` 且不 bit-exact
- 同一次 A1、scale 0.0625 比较中，PIM swap cycles 低于 MC，且 PIM `swap_dq_bytes` 为 0

不能支持：

- Bank-Local PIM-Swap 的 ACT、GRF 字节和 16-bank MC DQ 记账（子测试 7 未运行）
- ECC scrub 在孤立 bank 上的清洗行为（子测试 5 未运行）
- HBM3_ECS / on-die SEC、rot_xor、REG_REF 的单元断言（子测试 8–10 未运行）
- 良性开销、sub-1K、real-14.5K、HBM3 x32 带宽、能量“3 倍以上下降”、A5 的 O6 结论
- 任何需要 N 次重复、置信区间或与 ReLoop-MC 同规模配对的论文数字
