import os
import numpy as np
import pandas as pd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.ticker as ticker
import shutil

import sys
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '../harness')))
from stats import wilson

plt.rcParams.update({
    "font.family": "DejaVu Serif",
    "pdf.fonttype": 42,
    "ps.fonttype": 42,
    "font.size": 8,
    "axes.labelsize": 8,
    "axes.titlesize": 8.2,
    "xtick.labelsize": 7,
    "ytick.labelsize": 7,
    "legend.fontsize": 7,
    "axes.linewidth": 0.6,
})

COLORS = {
    "NONE": "#595959",
    "REACT": "#E69F00",
    "PARA": "#56B4E9",
    "FIX": "#0072B2",
    "ADA": "#009E73",
    "OURS": "#D55E00",
}

MARKERS = {
    "NONE": "o",
    "REACT": "^",
    "PARA": "D",
    "FIX": "s",
    "ADA": "v",
    "OURS": "*",
}

HATCHES = {
    "NONE": "",
    "REACT": "..",
    "PARA": "\\\\",
    "FIX": "//",
    "ADA": "xx",
    "OURS": "",
}

NAME_MAP = {
    "OURS": "ReLoop",
    "OURS-CE": "-CE",
    "OURS-SCRUB": "-SCRUB",
    "OURS-EPOCH": "-EPOCH",
    "OURS-G1.5": "G1.5",
    "OURS-DET": "-DET",
}

def map_name(n):
    return NAME_MAP.get(n, n)

BASE_DIR = "f:/2026summer/Rowhammer-main/phase3_exp"
RES_DIR = os.path.join(BASE_DIR, "results/m3_clean")
FIG_DIR_CLEAN = os.path.join(BASE_DIR, "figures_clean")
FIG_DIR_LATEX = "f:/2026summer/Rowhammer-main/reloop_dsn_latex_framework/reloop_dsn_paper/figures/pdf"

os.makedirs(FIG_DIR_CLEAN, exist_ok=True)
os.makedirs(FIG_DIR_LATEX, exist_ok=True)

e5_summary = pd.read_csv(os.path.join(RES_DIR, "E5_clean_summary.csv"))
e5_runs = pd.read_csv(os.path.join(RES_DIR, "E5_clean_runs.csv"))
m4_benign = pd.read_csv(os.path.join(RES_DIR, "M4_v2_benign_overhead.csv"))
v2_summary = pd.read_csv(os.path.join(RES_DIR, "V2_summary.csv"))
hbm3_summary = pd.read_csv(os.path.join(RES_DIR, "HBM3_summary.csv"))
e6_summary = pd.read_csv(os.path.join(RES_DIR, "E6_clean_summary.csv"))
e7_sens = pd.read_csv(os.path.join(RES_DIR, "E7_sensitivity.csv"))

schemes = ["NONE", "REACT", "PARA", "FIX", "ADA", "OURS"]

# =============================================================
# FIGURE 6: fig6_overhead_vs_failure.pdf (figsize=(7.16, 2.65))
# =============================================================
fig, axes = plt.subplots(1, 3, figsize=(7.16, 2.65))
plt.subplots_adjust(wspace=0.33, bottom=0.23, top=0.80, left=0.07, right=0.98)

for ax in axes:
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)

handles = [plt.Rectangle((0,0),1,1, color=COLORS[s]) for s in schemes]
labels = [map_name(s) for s in schemes]
fig.legend(handles, labels, loc="upper center", ncol=6, frameon=False, bbox_to_anchor=(0.5, 0.99), fontsize=7)

# Panel (a): Benign Overhead vs Escape
ax = axes[0]
ax.set_title("(a) Benign Overhead vs. Escape", fontsize=8.2, pad=4)

pooled_esc = {}
for s in schemes:
    df_s = e5_summary[e5_summary["scheme"] == s]
    tot_esc = int(df_s["O6"].sum())
    tot_runs = int(df_s["n_success"].sum())
    if s == "OURS":
        assert tot_esc == 0, "ReLoop O6 escape must be 0 in E5!"
    p_val, ci_low, ci_high = wilson(tot_esc, tot_runs)
    pct = 100.0 * p_val if p_val is not None else 0.0
    err_low = 100.0 * (p_val - ci_low) if p_val and ci_low else 0.0
    err_high = 100.0 * (ci_high - p_val) if p_val and ci_high else 0.0
    pooled_esc[s] = (pct, err_low, err_high)

m4_s = m4_benign[m4_benign["scale"] == 0.0625]
ovh_v1 = {}
ovh_v2 = {}
for s in schemes:
    if s == "REACT":
        ovh_v1[s] = 0.0
        ovh_v2[s] = 0.0
    else:
        sub = m4_s[m4_s["scheme"] == s]
        ovh_v1[s] = sub["v1_overhead_pct"].mean() if not sub.empty else 0.0
        ovh_v2[s] = sub["v2_overhead_pct"].mean() if not sub.empty else 0.0

ax.set_xscale("symlog", linthresh=10.0)
ax.set_xticks([0, 5, 15, 40, 100, 400])
ax.set_xticklabels(["0", "5", "15", "40", "100", "400"])
ax.set_xlim(-1.2, 470)
ax.set_ylim(-0.7, 17.5)

for s in schemes:
    y, el, eh = pooled_esc[s]
    x1 = ovh_v1[s]
    x2 = ovh_v2[s]
    ax.plot(x1, y, marker=MARKERS[s], markersize=5.2, markerfacecolor="white", markeredgecolor=COLORS[s], linestyle="None")
    ax.plot([x1, x2], [y, y], linestyle=":", linewidth=0.7, alpha=0.7, color=COLORS[s])
    ax.errorbar(x2, y, yerr=[[el], [eh]], fmt=MARKERS[s], markersize=5.5, markerfacecolor=COLORS[s], markeredgecolor=COLORS[s], color=COLORS[s], elinewidth=0.8, capsize=2)

ax.grid(True, which="both", color="#E2E8F0", linestyle="--", linewidth=0.45, zorder=0)
ax.set_axisbelow(True)
ax.set_xlabel("Mean Benign Overhead (%)", fontsize=8)
ax.set_ylabel("Output Escape Rate (O6) (%)", fontsize=8)

from matplotlib.lines import Line2D
legend_elements = [
    Line2D([0], [0], marker='o', color='w', markerfacecolor='w', markeredgecolor='#595959', markersize=5, label='v1 (4-burst)'),
    Line2D([0], [0], marker='o', color='w', markerfacecolor='#595959', markeredgecolor='#595959', markersize=5, label='v2 (4-BG)')
]
ax.legend(handles=legend_elements, loc="upper right", fontsize=5.8, frameon=True, facecolor="white", edgecolor="#CBD5E1", handletextpad=0.2)

ax.annotate("ReLoop\n(0% O6, <=0.17%)", xy=(ovh_v2["OURS"], 0.0), xytext=(8.5, 6.2),
            arrowprops=dict(arrowstyle="->", color="#D55E00", lw=0.8),
            fontsize=6.2, fontweight="bold", color="#D55E00")

# Panel (b): Detector-Evading DEC x A3
ax = axes[1]
ax.set_title("(b) Detector-Evading Trade-Off (DEC x A3)", fontsize=8.2, pad=4)

base_none_cycles = float(e5_summary[(e5_summary["workload"]=="DEC") & (e5_summary["scheme"]=="NONE") & (e5_summary["attack"]=="A3")]["mean_cycles"].iloc[0])

ax.set_xscale("symlog", linthresh=15.0)
ax.set_xticks([0, 10, 40, 120, 300, 750])
ax.set_xticklabels(["0", "10", "40", "120", "300", "750"])
ax.set_xlim(-2, 850)
ax.set_ylim(-0.8, 16.5)

for s in schemes:
    row_v1 = e5_summary[(e5_summary["workload"]=="DEC") & (e5_summary["attack"]=="A3") & (e5_summary["scheme"]==s)]
    if not row_v1.empty:
        cyc_v1 = float(row_v1["mean_cycles"].iloc[0])
        x_v1 = 100.0 * (cyc_v1 / base_none_cycles - 1.0)
        y_v1 = float(row_v1["O6_pct"].iloc[0]) if "O6_pct" in row_v1.columns else 100.0 * float(row_v1["O6"].iloc[0]) / float(row_v1["n_success"].iloc[0])
        
        ax.plot(x_v1, y_v1, marker=MARKERS[s], markersize=5.2, markerfacecolor="white", markeredgecolor=COLORS[s], linestyle="None")
        
        row_v2 = v2_summary[(v2_summary["workload"]=="DEC") & (v2_summary["attack"]=="A3") & (v2_summary["scheme"]==s)]
        if not row_v2.empty:
            cyc_v2 = float(row_v2["mean_cycles"].iloc[0])
            x_v2 = 100.0 * (cyc_v2 / base_none_cycles - 1.0)
            y_v2 = float(row_v2["O6_pct"].iloc[0]) if "O6_pct" in row_v2.columns else 100.0 * float(row_v2["O6"].iloc[0]) / float(row_v2["n_success"].iloc[0])
            
            ax.plot([x_v1, x_v2], [y_v1, y_v2], linestyle=":", linewidth=0.7, color=COLORS[s])
            ax.plot(x_v2, y_v2, marker=MARKERS[s], markersize=5.5, markerfacecolor=COLORS[s], markeredgecolor=COLORS[s], color=COLORS[s])

ax.grid(True, which="both", color="#E2E8F0", linestyle="--", linewidth=0.45, zorder=0)
ax.set_axisbelow(True)
ax.set_xlabel("DEC x A3 Cycle Overhead (%)", fontsize=8)
ax.set_ylabel("DEC x A3 Escape (%)", fontsize=8)

ax.annotate("ReLoop v2\n(0% O6, +36.6%)", xy=(36.6, 0.0), xytext=(28, 5.5),
            arrowprops=dict(arrowstyle="->", color="#D55E00", lw=0.8),
            fontsize=6.2, fontweight="bold", color="#D55E00")

# Panel (c): DEC x A3 Outcomes
ax = axes[2]
ax.set_title("(c) DEC x A3 Outcomes", fontsize=8.2, pad=4)

bars_c_labels = ["NONE", "REACT", "FIX", "ADA", "ReLoop", "ADA (H3)", "ReLoop (H3)"]

o1_list, o2_list, o3_list, o6_list = [], [], [], []

for s in ["NONE", "REACT", "FIX", "ADA", "OURS"]:
    row = e5_summary[(e5_summary["workload"]=="DEC") & (e5_summary["attack"]=="A3") & (e5_summary["scheme"]==s)].iloc[0]
    n_succ = float(row["n_success"])
    o1_list.append(100.0 * float(row["O1"]) / n_succ)
    o2_list.append(100.0 * float(row["O2"]) / n_succ)
    o3_list.append(100.0 * float(row["O3"]) / n_succ)
    o6_list.append(100.0 * float(row["O6"]) / n_succ)

for s in ["ADA", "OURS"]:
    row = hbm3_summary[(hbm3_summary["workload"]=="DEC") & (hbm3_summary["attack"]=="A3") & (hbm3_summary["scheme"]==s)].iloc[0]
    n_succ = float(row["n_success"])
    o1_list.append(100.0 * float(row["O1"]) / n_succ)
    o2_list.append(100.0 * float(row["O2"]) / n_succ)
    o3_list.append(100.0 * float(row["O3"]) / n_succ)
    o6_list.append(100.0 * float(row["O6"]) / n_succ)

x_pos = np.arange(len(bars_c_labels))
width = 0.58

ax.bar(x_pos, o1_list, width, label="O1", color="#CBD5E1")
ax.bar(x_pos, o2_list, width, bottom=o1_list, label="O2", color="#56B4E9")
ax.bar(x_pos, o3_list, width, bottom=np.array(o1_list)+np.array(o2_list), label="O3", color="#009E73")
ax.bar(x_pos, o6_list, width, bottom=np.array(o1_list)+np.array(o2_list)+np.array(o3_list), label="O6", color="#D55E00", hatch="//")

ax.set_xticks(x_pos)
ax.set_xticklabels(bars_c_labels, fontsize=5.8, rotation=30, ha="right")
ax.set_ylim(0, 122)
ax.set_ylabel("Outcome Breakdown (%)", fontsize=8)
ax.grid(True, axis="y", color="#E2E8F0", linestyle="--", linewidth=0.45, zorder=0)
ax.set_axisbelow(True)

ax.legend(loc="upper center", ncol=4, fontsize=5.5, frameon=False, bbox_to_anchor=(0.5, 1.02), handletextpad=0.2, columnspacing=0.8)

for i, v in enumerate(o6_list):
    if v > 0:
        tot = o1_list[i] + o2_list[i] + o3_list[i] + v
        ax.text(i, tot + 2.5, f"{v:.0f}%", ha="center", va="bottom", fontsize=5.5, fontweight="bold", color="#B91C1C")

fig.savefig(os.path.join(FIG_DIR_CLEAN, "fig6_overhead_vs_failure.pdf"))
fig.savefig(os.path.join(FIG_DIR_CLEAN, "fig6_overhead_vs_failure.png"), dpi=300)
plt.close(fig)
print("Figure 6 generated successfully.")


# =============================================================
# FIGURE 7: fig7_e5_throughput.pdf (2x3 panel grid)
# =============================================================
fig, axes = plt.subplots(2, 3, figsize=(7.16, 2.75), sharex=True, sharey=True)
plt.subplots_adjust(wspace=0.12, hspace=0.22, bottom=0.16, top=0.84, left=0.08, right=0.98)

handles_7 = [plt.Rectangle((0,0),1,1, color=COLORS[s], hatch=HATCHES[s]) for s in schemes]
labels_7 = [map_name(s) for s in schemes]
fig.legend(handles_7, labels_7, loc="upper center", ncol=6, frameon=False, bbox_to_anchor=(0.5, 0.99), fontsize=7)

workloads = ["W2", "DEC"]
attacks = ["A1", "A3", "A4"]

for r, w in enumerate(workloads):
    for c, a in enumerate(attacks):
        ax = axes[r, c]
        panel_idx = r * 3 + c
        ax.set_title(f"({chr(ord('a') + panel_idx)}) {w} \u00d7 {a}", fontsize=7.6, pad=2.5)
        ax.spines["top"].set_visible(False)
        ax.spines["right"].set_visible(False)
        
        sub = e5_summary[(e5_summary["workload"] == w) & (e5_summary["attack"] == a)].set_index("scheme")
        pim_items = round(float(sub.loc["PARA", "mean_cycles"]) * float(sub.loc["PARA", "mean_effective_throughput"]))
        assert pim_items in (7059, 16031), f"Unexpected pim_items {pim_items}"
        ideal_tput = pim_items / float(sub.loc["NONE", "mean_cycles"])
        
        x_pos = np.arange(len(schemes))
        norm_tputs = []
        o6_pcts = []
        
        for s in schemes:
            row = sub.loc[s]
            tput = float(row["mean_effective_throughput"]) / ideal_tput
            assert 0.40 <= tput <= 1.01, f"Normalized throughput {tput} out of bounds for {w} {a} {s}"
            norm_tputs.append(tput)
            
            o6_cnt = int(row["O6"])
            n_succ = int(row["n_success"])
            o6_pcts.append(100.0 * o6_cnt / n_succ)
            
        ax.bar(x_pos, norm_tputs, width=0.6, color=[COLORS[s] for s in schemes], hatch=[HATCHES[s] for s in schemes], edgecolor="#1F2937", linewidth=0.45)
        
        ax.axhline(1.0, color="#94A3B8", linestyle="--", linewidth=0.5)
        ax.set_xticks(x_pos)
        if r == 1:
            ax.set_xticklabels([map_name(s) for s in schemes], fontsize=6.3, rotation=25, ha="right")
        else:
            ax.set_xticklabels([])
            
        ax.set_ylim(0, 1.18)
        ax.grid(True, axis="y", color="#E2E8F0", linestyle="--", linewidth=0.45, zorder=0)
        ax.set_axisbelow(True)
        
        if c == 0:
            ax.set_ylabel("Norm. Eff. Tput", fontsize=7.5)
            
        for i, (tp, o6) in enumerate(zip(norm_tputs, o6_pcts)):
            if o6 > 0:
                ax.text(i, tp + 0.025, f"{o6:.0f}% O6", ha="center", va="bottom", fontsize=5.3, fontweight="bold", color="#B91C1C")

fig.savefig(os.path.join(FIG_DIR_CLEAN, "fig7_e5_throughput.pdf"))
fig.savefig(os.path.join(FIG_DIR_CLEAN, "fig7_e5_throughput.png"), dpi=300)
plt.close(fig)
print("Figure 7 generated successfully.")


# =============================================================
# FIGURE 8: fig8_e7_sensitivity.pdf (1x3 subplot grid)
# =============================================================
fig, axes = plt.subplots(1, 3, figsize=(7.16, 2.65))
plt.subplots_adjust(wspace=0.33, bottom=0.24, top=0.84, left=0.07, right=0.98)

for ax in axes:
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)

# Panel (a): Arch Parameter Sweep
ax = axes[0]
ax.set_title("(a) Arch. Parameter Sweep", fontsize=8.2, pad=4)

base_a1 = float(e5_runs[(e5_runs["workload"]=="DEC") & (e5_runs["scheme"]=="OURS") & (e5_runs["attack"]=="A1") & (e5_runs["index"]<100)]["cycles"].mean())
base_a3 = float(e5_runs[(e5_runs["workload"]=="DEC") & (e5_runs["scheme"]=="OURS") & (e5_runs["attack"]=="A3") & (e5_runs["index"]<100)]["cycles"].mean())

variants_a = [
    ("n16", "n=16"), ("n32", "n=32"), ("BASE", "n=64*"), ("n128", "n=128"), ("n256", "n=256"),
    ("k7", "k=7"), ("k31", "k=31"), ("d64", "d=64"), ("d128", "d=128"), ("gran_cw", "CW")
]

y_a1_list, y_a3_list = [], []
for v_code, _ in variants_a:
    if v_code == "BASE":
        y_a1_list.append(1.0)
        y_a3_list.append(1.0)
    else:
        cyc_a1 = float(e7_sens[(e7_sens["variant"]==v_code) & (e7_sens["workload"]=="DEC") & (e7_sens["attack"]=="A1")]["mean_cycles"].mean())
        cyc_a3 = float(e7_sens[(e7_sens["variant"]==v_code) & (e7_sens["workload"]=="DEC") & (e7_sens["attack"]=="A3")]["mean_cycles"].mean())
        y_a1_list.append(cyc_a1 / base_a1)
        y_a3_list.append(cyc_a3 / base_a3)

assert y_a1_list[4] > 2.6, f"n=256 A1 norm cycles {y_a1_list[4]} should be > 2.6"

x_p = np.arange(len(variants_a))
ax.plot(x_p, y_a1_list, marker="o", color="#0072B2", linewidth=1.2, markersize=4.5, label="A1")
ax.plot(x_p, y_a3_list, marker="*", color="#D55E00", linewidth=1.2, markersize=5.5, label="A3")
ax.axhline(1.0, color="#595959", linestyle="--", linewidth=0.8)

ax.set_xticks(x_p)
ax.set_xticklabels([lbl for _, lbl in variants_a], fontsize=6, rotation=32, ha="right")
ax.set_ylim(0.65, 2.95)
ax.set_ylabel("Normalized Cycles", fontsize=8)
ax.grid(True, color="#E2E8F0", linestyle="--", linewidth=0.45, zorder=0)
ax.set_axisbelow(True)
ax.legend(loc="upper left", fontsize=6, frameon=False)
ax.text(0.53, 0.78, "2,000/2,000 runs:\n0% O6 escape", transform=ax.transAxes, fontsize=5.5, fontweight="bold", color="#009E73", bbox=dict(boxstyle="round,pad=0.2", fc="white", ec="#CBD5E1", lw=0.5))

# Panel (b): Dist & VRD Robustness (A3)
ax = axes[1]
ax.set_title("(b) Dist. & VRD Robustness", fontsize=8.2, pad=4)

variants_b = [
    ("BASE", "LogN*"), ("dist_uniform", "Unif"), ("dist_shifted_exponential", "Exp"),
    ("vrd_5.0", "VRD 5x"), ("vrd_2.0", "VRD 2x"), ("vrd_1.0", "VRD 1x")
]

o1_b, o2_b, o3_b, o6_b = [], [], [], []
for v_code, _ in variants_b:
    if v_code == "BASE":
        sub_b = e5_runs[(e5_runs["workload"]=="DEC") & (e5_runs["scheme"]=="OURS") & (e5_runs["attack"]=="A3") & (e5_runs["index"]<100)]
        n_s = len(sub_b)
        o1_b.append(100.0 * len(sub_b[sub_b["outcome"] == "O1"]) / n_s)
        o2_b.append(100.0 * len(sub_b[sub_b["outcome"] == "O2"]) / n_s)
        o3_b.append(100.0 * len(sub_b[sub_b["outcome"] == "O3"]) / n_s)
        o6_b.append(100.0 * len(sub_b[sub_b["outcome"] == "O6"]) / n_s)
    else:
        row_b = e7_sens[(e7_sens["variant"]==v_code) & (e7_sens["workload"]=="DEC") & (e7_sens["attack"]=="A3")].iloc[0]
        n_s = float(row_b["n_success"])
        o1_b.append(100.0 * float(row_b["O1"]) / n_s)
        o2_b.append(100.0 * float(row_b["O2"]) / n_s)
        o3_b.append(100.0 * float(row_b["O3"]) / n_s)
        o6_b.append(100.0 * float(row_b["O6"]) / n_s)

x_p2 = np.arange(len(variants_b))
ax.bar(x_p2, o1_b, width=0.55, label="O1", color="#CBD5E1")
ax.bar(x_p2, o2_b, width=0.55, bottom=o1_b, label="O2", color="#56B4E9")
ax.bar(x_p2, o3_b, width=0.55, bottom=np.array(o1_b)+np.array(o2_b), label="O3", color="#009E73")
ax.bar(x_p2, o6_b, width=0.55, bottom=np.array(o1_b)+np.array(o2_b)+np.array(o3_b), label="O6", color="#B91C1C", hatch="//")

ax.set_xticks(x_p2)
ax.set_xticklabels([lbl for _, lbl in variants_b], fontsize=6, rotation=25, ha="right")
ax.set_ylim(0, 120)
ax.set_ylabel("Outcome Breakdown (%)", fontsize=8)
ax.grid(True, axis="y", color="#E2E8F0", linestyle="--", linewidth=0.45, zorder=0)
ax.set_axisbelow(True)
ax.legend(loc="upper center", ncol=4, fontsize=5.5, frameon=False, bbox_to_anchor=(0.5, 1.02), handletextpad=0.2)

for i, o6 in enumerate(o6_b):
    if o6 > 0:
        tot = o1_b[i] + o2_b[i] + o3_b[i] + o6
        ax.text(i, tot + 2.5, f"{o6:.0f}% O6", ha="center", va="bottom", fontsize=5.5, fontweight="bold", color="#B91C1C")

# Panel (c): E6 Coupling Ablations (DEC)
ax = axes[2]
ax.set_title("(c) E6 Coupling Ablations", fontsize=8.2, pad=4)
ax.set_ylim(0, 1.08)

abl_codes = ["OURS", "OURS-CE", "OURS-SCRUB", "OURS-EPOCH", "OURS-G1.5", "OURS-DET"]
abl_labels = ["ReLoop", "-CE", "-SCRUB", "-EPOCH", "G1.5", "-DET"]

a3_flips, a3_latent, a1_flips = [], [], []
for code in abl_codes:
    if code == "OURS":
        a3_flips.append(float(e5_runs[(e5_runs["workload"]=="DEC") & (e5_runs["scheme"]=="OURS") & (e5_runs["attack"]=="A3") & (e5_runs["index"]<100)]["flips"].mean()))
        a3_latent.append(float(e5_runs[(e5_runs["workload"]=="DEC") & (e5_runs["scheme"]=="OURS") & (e5_runs["attack"]=="A3") & (e5_runs["index"]<100)]["latent_flips"].mean()))
        a1_flips.append(float(e5_runs[(e5_runs["workload"]=="DEC") & (e5_runs["scheme"]=="OURS") & (e5_runs["attack"]=="A1") & (e5_runs["index"]<100)]["flips"].mean()))
    else:
        row_e6 = e6_summary[(e6_summary["workload"]=="DEC") & (e6_summary["scheme"]==code) & (e6_summary["attack"]=="A3")].iloc[0]
        a3_flips.append(float(row_e6["mean_flips"]))
        a3_latent.append(float(row_e6["mean_latent_flips"]))
        row_e6_a1 = e6_summary[(e6_summary["workload"]=="DEC") & (e6_summary["scheme"]==code) & (e6_summary["attack"]=="A1")].iloc[0]
        a1_flips.append(float(row_e6_a1["mean_flips"]))

x_p3 = np.arange(len(abl_labels))
width_bar = 0.25

ax.bar(x_p3 - width_bar, a3_flips, width_bar, label="A3 Flips", color="#0072B2")
ax.bar(x_p3, a3_latent, width_bar, label="A3 Latent", color="#E69F00", hatch="//")
ax.bar(x_p3 + width_bar, a1_flips, width_bar, label="A1 Flips", color="#009E73", hatch="xx")

ax.set_xticks(x_p3)
ax.set_xticklabels(abl_labels, fontsize=6, rotation=25, ha="right")
ax.grid(True, axis="y", color="#E2E8F0", linestyle="--", linewidth=0.45, zorder=0)
ax.set_axisbelow(True)
ax.legend(loc="upper left", fontsize=5.5, frameon=False)

ax.annotate("2% Mis-Rec.\nO6", xy=(3 - width_bar, a3_flips[3]), xytext=(3.18, 0.89),
            ha="center", fontsize=5.4, fontweight="bold", color="#B91C1C",
            arrowprops=dict(arrowstyle="->", color="#B91C1C", lw=0.7))

ax.annotate("+16.8%\nA1 cyc", xy=(4 - width_bar, a3_flips[4] + 0.01), xytext=(4.35, 0.66),
            ha="center", fontsize=5.4, fontweight="bold", color="#0072B2",
            arrowprops=dict(arrowstyle="->", color="#0072B2", lw=0.7))

fig.savefig(os.path.join(FIG_DIR_CLEAN, "fig8_e7_sensitivity.pdf"))
fig.savefig(os.path.join(FIG_DIR_CLEAN, "fig8_e7_sensitivity.png"), dpi=300)
plt.close(fig)
print("Figure 8 regenerated successfully with G1.5 fix.")

for fname in ["fig6_overhead_vs_failure.pdf", "fig7_e5_throughput.pdf", "fig8_e7_sensitivity.pdf"]:
    src = os.path.join(FIG_DIR_CLEAN, fname)
    dst = os.path.join(FIG_DIR_LATEX, fname)
    shutil.copy2(src, dst)
    print(f"Copied {fname} to {FIG_DIR_LATEX}")

print("All tasks completed successfully!")
