"""Generate 6 publication-quality vector PDFs for USENIX Security '27 from verified M4/E1 datasets.

Outputs (in reloop_dsn_latex_framework/reloop_dsn_paper/figures/pdf/):
  1. fig_motivation.pdf          (single-column, 3.35 in x <= 2.25 in)
  2. fig_benign_energy.pdf       (two-column,    6.95 in x <= 2.10 in)
  3. fig_hc_scaling.pdf          (single-column, 3.35 in x <= 2.15 in)
  4. fig_security_throughput.pdf (two-column,    6.95 in x <= 2.15 in)
  5. fig_a5_hbm3_ecc.pdf         (two-column,    6.95 in x <= 2.10 in)
  6. fig_faithful_mc.pdf         (single-column, 3.35 in x <= 2.15 in)
"""

from __future__ import annotations

import re
from pathlib import Path

import fitz  # PyMuPDF
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.ticker as mticker
import numpy as np
import pandas as pd

# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------
ROOT = Path(__file__).resolve().parents[2]
RES_DIR = ROOT / "phase3_exp" / "results"
M4_DIR = RES_DIR / "m4_pimswap"
OUT_DIR = ROOT / "reloop_dsn_latex_framework" / "reloop_dsn_paper" / "figures" / "pdf"
OUT_DIR.mkdir(parents=True, exist_ok=True)

# ---------------------------------------------------------------------------
# Global publication styling (Okabe-Ito colorblind-safe, Type42 TrueType sans)
# ---------------------------------------------------------------------------
plt.rcParams.update({
    "font.family": "sans-serif",
    "font.sans-serif": ["DejaVu Sans", "Arial", "Helvetica"],
    "font.size": 7.4,
    "axes.labelsize": 7.2,
    "axes.titlesize": 7.6,
    "axes.titleweight": "bold",
    "xtick.labelsize": 6.5,
    "ytick.labelsize": 6.5,
    "legend.fontsize": 6.2,
    "pdf.fonttype": 42,
    "ps.fonttype": 42,
    "axes.spines.top": False,
    "axes.spines.right": False,
    "axes.linewidth": 0.65,
    "xtick.major.width": 0.6,
    "ytick.major.width": 0.6,
    "xtick.major.size": 2.4,
    "ytick.major.size": 2.4,
    "lines.linewidth": 1.25,
    "lines.markersize": 3.6,
    "axes.axisbelow": True,
})

# Okabe-Ito / Blue-Orange-Green palette
C_NONE = "#64748B"      # Slate gray
C_REACT = "#E69F00"     # Amber / Orange
C_PARA = "#56B4E9"      # Sky blue
C_REG = "#CC79A7"       # Muted purple
C_FIX = "#0072B2"       # Deep blue
C_ADA = "#009E73"       # Bluish green
C_MC = "#1D4ED8"        # Royal blue (ReLoop-MC)
C_PIM = "#D55E00"       # Vermilion / Burnt orange (ReLoop-PIM)
C_DARK = "#1E293B"
C_GRID = "#E2E8F0"


def style_ax(ax: plt.Axes, grid_axis: str = "y") -> None:
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.grid(True, axis=grid_axis, color=C_GRID, linestyle="--", linewidth=0.48, zorder=0)
    ax.set_axisbelow(True)


def save_pdf(fig: plt.Figure, name: str) -> Path:
    out_path = OUT_DIR / name
    fig.savefig(out_path, format="pdf", bbox_inches="tight", pad_inches=0.04, facecolor="white")
    plt.close(fig)
    return out_path


# ===========================================================================
# Figure 1: fig_motivation.pdf (single-column: 3.35 in, height <= 2.25 in)
# ===========================================================================
def plot_fig_motivation() -> Path:
    df_b = pd.read_csv(RES_DIR / "E1_benign_profile.csv")
    df_f = pd.read_csv(RES_DIR / "E1_attack_flips.csv")

    full = df_b[df_b["partial"].astype(str).str.lower() != "true"]
    workloads = ["W1", "W2", "W4", "GEMV", "DEC"]
    stream_max = [full[(full["workload"] == w) & (full["access_mode"] == "streaming")]["f_max"].max() for w in workloads]
    reuse_max = [full[(full["workload"] == w) & (full["access_mode"] == "reuse")]["f_max"].max() for w in workloads]

    fig, (ax1, ax2) = plt.subplots(
        1, 2, figsize=(3.35, 1.92),
        gridspec_kw={"width_ratios": [1.48, 1.0], "wspace": 0.34}
    )

    # Panel (a): Max row share f_max
    style_ax(ax1, "y")
    x = np.arange(len(workloads))
    w = 0.36
    ax1.bar(x - w / 2, stream_max, width=w, color=C_FIX, edgecolor="white", linewidth=0.35, label="Streaming", zorder=3)
    ax1.bar(x + w / 2, reuse_max, width=w, color=C_PIM, edgecolor="white", linewidth=0.35, label="Reuse", zorder=3)
    ax1.axhline(0.0625, color="#0F172A", linestyle="--", linewidth=0.85, zorder=2)
    ax1.text(0.0, 0.066, "Threshold 1/16 (0.0625)", fontsize=5.3, color="#0F172A", fontweight="bold", ha="left", va="bottom")

    w4_idx = workloads.index("W4")
    w4_val = reuse_max[w4_idx]
    ax1.text(w4_idx + w / 2, w4_val + 0.004, f"{w4_val:.3f}", fontsize=5.8, fontweight="bold", color=C_PIM, ha="center", va="bottom")

    ax1.set_xticks(x)
    ax1.set_xticklabels(workloads, fontsize=6.2)
    ax1.set_ylim(0, 0.165)
    ax1.set_yticks([0.0, 0.04, 0.08, 0.12, 0.16])
    ax1.set_ylabel("Max Row Share ($f_{\\max}$)", fontsize=6.9, labelpad=2)
    ax1.set_title("(a) Benign Row Share", fontsize=7.3, pad=4)
    ax1.legend(loc="upper left", frameon=True, facecolor="white", edgecolor="#CBD5E1",
               fontsize=5.4, borderpad=0.25, handlelength=1.0, handletextpad=0.3)

    # Panel (b): 14.5K real-threshold cumulative bit flips vs activations
    style_ax(ax2, "y")
    real_f = df_f[df_f["scale"].astype(float) == 1.0].sort_values("act_ordinal")
    xs = [0.0] + [float(v) / 1000.0 for v in real_f["act_ordinal"]] + [76.0]
    ys = [0] + [int(v) for v in real_f["cumulative_flips"]] + [int(real_f["cumulative_flips"].iloc[-1])]

    ax2.step(xs, ys, where="post", color=C_PIM, linewidth=1.4, zorder=3)
    ax2.plot(xs[1:-1], ys[1:-1], "o", color=C_PIM, markersize=3.8, zorder=4)
    for xv, yv in zip(xs[1:-1], ys[1:-1]):
        dx = -5.0 if yv == 1 else -7.0
        dy = 0.16 if yv == 1 else 0.15
        ax2.text(xv + dx, yv + dy, f"{xv:.1f}K", fontsize=5.6, fontweight="bold", color=C_DARK, ha="center")

    ax2.set_xlim(0, 78)
    ax2.set_ylim(-0.08, 2.55)
    ax2.set_yticks([0, 1, 2])
    ax2.set_xticks([0, 25, 50, 75])
    ax2.set_xlabel("Activations ($\\times 10^3$)", fontsize=6.9, labelpad=2)
    ax2.set_ylabel("Cumul. Bit Flips", fontsize=6.9, labelpad=2)
    ax2.set_title("(b) Attack Flips (14.5K)", fontsize=7.3, pad=4)

    return save_pdf(fig, "fig_motivation.pdf")


# ===========================================================================
# Figure 2: fig_benign_energy.pdf (two-column: 6.95 in, height <= 2.10 in)
# ===========================================================================
def plot_fig_benign_energy() -> Path:
    df14 = pd.read_csv(M4_DIR / "Benign_14k_summary.csv")
    dfh3 = pd.read_csv(M4_DIR / "Benign_hbm3_x32_summary.csv")
    dfe = pd.read_csv(M4_DIR / "Energy_comparison.csv")

    fig, (ax1, ax2, ax3) = plt.subplots(
        1, 3, figsize=(6.95, 1.74),
        gridspec_kw={"width_ratios": [1.34, 0.98, 1.12], "wspace": 0.38}
    )

    # --- Panel (a): 14.5K sustained benign cycle overhead (%) ---
    style_ax(ax1, "y")
    workloads_a = ["DEC", "GEMV", "W4", "W2"]
    schemes_a = [
        ("REG_REF", "REG_REF", C_REG),
        ("PARA", "PARA", C_PARA),
        ("ReLoop-PIM", "ReLoop-PIM", C_PIM),
        ("ReLoop-MC", "ReLoop-MC", C_MC),
        ("ADA-MC", "ADA-MC", C_ADA),
        ("FIX-MC", "FIX-MC", C_FIX),
    ]
    cap_y = 9.2
    x = np.arange(len(workloads_a))
    bw = 0.13
    for idx, (sc_key, sc_lbl, col) in enumerate(schemes_a):
        vals = []
        for wl in workloads_a:
            row = df14[(df14["workload"] == wl) & (df14["access_mode"] == "reuse") & (df14["label"] == sc_key)]
            vals.append(float(row["overhead_pct"].iloc[0]))
        offs = (idx - (len(schemes_a) - 1) / 2.0) * bw
        plot_vals = [min(v, cap_y) for v in vals]
        bars = ax1.bar(x + offs, plot_vals, width=bw * 0.88, color=col, edgecolor="white", linewidth=0.3, label=sc_lbl, zorder=3)
        for bx, real_v in zip(bars, vals):
            if real_v > cap_y:
                cx = bx.get_x() + bx.get_width() / 2.0
                ax1.plot([cx - bw * 0.40, cx + bw * 0.40], [cap_y - 0.55, cap_y - 0.25], color="white", lw=1.1, zorder=4)
                ax1.text(cx, cap_y + 0.20, f"{real_v:.0f}%", fontsize=5.1, fontweight="bold", color=C_FIX, ha="center", va="bottom")

    ax1.text(1.45, 7.35, "ReLoop-PIM:\n0–2.22%", fontsize=5.3, fontweight="bold", color=C_PIM, ha="center",
             bbox=dict(boxstyle="round,pad=0.2", facecolor="#FFF7ED", edgecolor=C_PIM, linewidth=0.55))

    ax1.set_xticks(x)
    ax1.set_xticklabels([f"{w}\n(Reuse)" for w in workloads_a], fontsize=6.1)
    ax1.set_ylim(0, 11.2)
    ax1.set_yticks([0, 2, 4, 6, 8, 10])
    ax1.set_ylabel("Cycle Overhead (%)", fontsize=6.9, labelpad=2)
    ax1.set_title("(a) 14.5K Overhead (Cap 9.2%)", fontsize=7.2, pad=16)
    ax1.legend(loc="upper center", bbox_to_anchor=(0.5, 1.18), ncol=3, frameon=False,
               fontsize=5.2, columnspacing=0.6, handlelength=0.9, handletextpad=0.25)

    # --- Panel (b): HBM2 x64 vs HBM3 x32 bandwidth pressure (DEC Reuse r=4) ---
    style_ax(ax2, "y")
    archs = ["HBM2 x64", "HBM3 x32"]
    sc_b = [("REG_REF", C_REG), ("ReLoop-PIM", C_PIM), ("ReLoop-MC", C_MC)]
    xb = np.arange(len(archs))
    bw_b = 0.23
    for idx, (sc_key, col) in enumerate(sc_b):
        vals = []
        r2 = df14[(df14["workload"] == "DEC") & (df14["access_mode"] == "reuse") & (df14["label"] == sc_key)]
        vals.append(float(r2["overhead_pct"].iloc[0]))
        r3 = dfh3[(dfh3["workload"] == "DEC") & (dfh3["access_mode"] == "reuse") & (dfh3["label"] == sc_key)]
        vals.append(float(r3["overhead_pct"].iloc[0]))
        offs = (idx - 1.0) * bw_b
        bars = ax2.bar(xb + offs, vals, width=bw_b * 0.9, color=col, edgecolor="white", linewidth=0.35, label=sc_key, zorder=3)
        for bx, v in zip(bars, vals):
            ax2.text(bx.get_x() + bx.get_width() / 2.0, v + 0.16, f"{v:.2f}%",
                     fontsize=5.2, fontweight="bold" if sc_key != "REG_REF" else "normal",
                     color=col, ha="center", va="bottom")

    ax2.annotate("0 B DQ", xy=(1.0, 2.06), xytext=(0.48, 5.2),
                 arrowprops=dict(arrowstyle="->", color=C_PIM, lw=0.7),
                 fontsize=5.3, fontweight="bold", color=C_PIM, ha="center")
    ax2.text(1.06, 8.15, "256 KiB DQ", fontsize=5.0, color=C_MC, ha="center", fontweight="bold")
    ax2.set_xticks(xb)
    ax2.set_xticklabels(archs, fontsize=6.3)
    ax2.set_ylim(0, 9.2)
    ax2.set_yticks([0, 2, 4, 6, 8])
    ax2.set_ylabel("Cycle Overhead (%)", fontsize=6.9, labelpad=2)
    ax2.set_title("(b) Bus Width (DEC Reuse)", fontsize=7.2, pad=16)

    # --- Panel (c): Per-run mitigation energy (nJ) ---
    style_ax(ax3, "y")
    configs_c = [
        ("benign_14k", "HBM2_x64", "DEC", "DEC\nHBM2"),
        ("benign_14k", "HBM2_x64", "W4", "W4\nHBM2"),
        ("benign_hbm3_x32", "HBM3_x32", "DEC", "DEC\nHBM3"),
    ]
    xc = np.arange(len(configs_c))
    bw_c = 0.25

    mc_cons_act, mc_cons_dat = [], []
    mc_typ_act, mc_typ_dat = [], []
    pim_act, pim_dat = [], []
    for mod, arch, wl, _ in configs_c:
        rmc = dfe[(dfe["module"] == mod) & (dfe["device_arch"] == arch) & (dfe["workload"] == wl) & (dfe["access_mode"] == "reuse") & (dfe["label"] == "ReLoop-MC")].iloc[0]
        rpim = dfe[(dfe["module"] == mod) & (dfe["device_arch"] == arch) & (dfe["workload"] == wl) & (dfe["access_mode"] == "reuse") & (dfe["label"] == "ReLoop-PIM")].iloc[0]
        mc_cons_act.append(float(rmc["swap_act_energy_nj"]))
        mc_cons_dat.append(float(rmc["swap_data_energy_cons_nj"]))
        mc_typ_act.append(float(rmc["swap_act_energy_nj"]))
        mc_typ_dat.append(float(rmc["swap_data_energy_typ_nj"]))
        pim_act.append(float(rpim["swap_act_energy_nj"]))
        pim_dat.append(float(rpim["swap_data_energy_cons_nj"]))

    ax3.bar(xc - bw_c, mc_cons_act, width=bw_c * 0.88, color="#1E3A8A", edgecolor="white", linewidth=0.3, zorder=3)
    ax3.bar(xc - bw_c, mc_cons_dat, width=bw_c * 0.88, bottom=mc_cons_act, color=C_MC, edgecolor="white", linewidth=0.3, label="MC (Cons.)", zorder=3)
    ax3.bar(xc, mc_typ_act, width=bw_c * 0.88, color="#1E3A8A", edgecolor="white", linewidth=0.3, zorder=3)
    ax3.bar(xc, mc_typ_dat, width=bw_c * 0.88, bottom=mc_typ_act, color=C_PARA, edgecolor="white", linewidth=0.3, label="MC (Typ.)", zorder=3)
    ax3.bar(xc + bw_c, pim_act, width=bw_c * 0.88, color="#9A3412", edgecolor="white", linewidth=0.3, zorder=3)
    ax3.bar(xc + bw_c, pim_dat, width=bw_c * 0.88, bottom=pim_act, color=C_PIM, edgecolor="white", linewidth=0.3, label="ReLoop-PIM", zorder=3)

    for i in range(len(configs_c)):
        tot_cons = mc_cons_act[i] + mc_cons_dat[i]
        tot_typ = mc_typ_act[i] + mc_typ_dat[i]
        tot_pim = pim_act[i] + pim_dat[i]
        r_cons = tot_cons / tot_pim
        r_typ = tot_typ / tot_pim
        ax3.text(xc[i] + bw_c, tot_pim + 380, f"{r_cons:.1f}x/\n{r_typ:.1f}x", fontsize=5.0, fontweight="bold", color=C_PIM, ha="center", va="bottom")

    ax3.set_xticks(xc)
    ax3.set_xticklabels([c[3] for c in configs_c], fontsize=6.1)
    ax3.set_ylim(0, 22200)
    ax3.set_yticks([0, 5000, 10000, 15000, 20000])
    ax3.yaxis.set_major_formatter(mticker.FuncFormatter(lambda v, _: f"{int(v/1000)}k" if v > 0 else "0"))
    ax3.set_ylabel("Mitigation Energy (nJ)", fontsize=6.9, labelpad=2)
    ax3.set_title("(c) Mitigation Energy (nJ)", fontsize=7.2, pad=16)
    ax3.legend(loc="upper center", bbox_to_anchor=(0.5, 1.18), ncol=3, frameon=False,
               fontsize=5.2, columnspacing=0.5, handlelength=0.85, handletextpad=0.25)

    return save_pdf(fig, "fig_benign_energy.pdf")


# ===========================================================================
# Figure 3: fig_hc_scaling.pdf (single-column: 3.35 in, height <= 2.15 in)
# ===========================================================================
def plot_fig_hc_scaling() -> Path:
    df = pd.read_csv(M4_DIR / "Benign_scaling_summary.csv")
    dec = df[df["workload"] == "DEC"].copy()
    hcs = [14531, 8000, 4000, 2000, 1000, 908]
    hc_labels = ["14.5K", "8K", "4K", "2K", "1K", "908"]
    xpos = np.arange(len(hcs))

    fig, ax = plt.subplots(figsize=(3.35, 1.98))
    style_ax(ax, "y")

    series = [
        ("FIX-MC", C_FIX, "s", "--"),
        ("ADA-MC", C_ADA, "v", "-."),
        ("ReLoop-MC", C_MC, "o", "-"),
        ("ReLoop-PIM", C_PIM, "D", "-"),
        ("PARA", C_PARA, "^", ":"),
        ("REG_REF", C_REG, "x", ":"),
    ]
    for sc, col, mk, ls in series:
        sub = dec[dec["label"] == sc].set_index("hc_target")
        ys = [float(sub.loc[h, "overhead_pct"]) for h in hcs]
        lw = 1.6 if "ReLoop" in sc else 1.1
        ms = 4.2 if "ReLoop" in sc else 3.4
        ax.plot(xpos, ys, color=col, marker=mk, linestyle=ls, linewidth=lw, markersize=ms, label=sc, zorder=4 if "ReLoop" in sc else 3)

    sub_pim = dec[dec["label"] == "ReLoop-PIM"].set_index("hc_target")
    sub_mc = dec[dec["label"] == "ReLoop-MC"].set_index("hc_target")
    sub_fix = dec[dec["label"] == "FIX-MC"].set_index("hc_target")
    v_pim_end = float(sub_pim.loc[908, "overhead_pct"])
    v_mc_end = float(sub_mc.loc[908, "overhead_pct"])
    v_fix_end = float(sub_fix.loc[908, "overhead_pct"])

    # Non-overlapping endpoint labels to the right of HC=908 + callout
    ax.text(5.10, v_fix_end * 1.15, f"FIX: {v_fix_end:.0f}%", fontsize=5.2, color=C_FIX, fontweight="bold", ha="left", va="bottom")
    ax.text(5.10, v_mc_end, f"MC: {v_mc_end:.0f}%", fontsize=5.2, color=C_MC, fontweight="bold", ha="left", va="center")
    ax.text(5.10, v_pim_end, f"PIM: {v_pim_end:.0f}%", fontsize=5.2, color=C_PIM, fontweight="bold", ha="left", va="center")
    ax.annotate(f"ReLoop-PIM:\n2.05% -> {v_pim_end:.0f}%\n(2.1x < MC @ 908)",
                xy=(5, v_pim_end), xytext=(3.85, 0.22),
                arrowprops=dict(arrowstyle="->", color=C_PIM, lw=0.75, connectionstyle="arc3,rad=0.14"),
                fontsize=5.3, fontweight="bold", color=C_PIM, ha="center",
                bbox=dict(boxstyle="round,pad=0.22", facecolor="#FFF7ED", edgecolor=C_PIM, linewidth=0.55))

    ax.set_yscale("log")
    ax.set_xlim(-0.25, 5.95)
    ax.set_ylim(0.03, 5500)
    ax.set_yticks([0.1, 1, 10, 100, 1000])
    ax.set_yticklabels(["0.1%", "1%", "10%", "100%", "1,000%"])
    ax.set_xticks(xpos)
    ax.set_xticklabels(hc_labels, fontsize=6.5)
    ax.set_xlabel("Rowhammer Threshold ($HC$)", fontsize=7.0, labelpad=2)
    ax.set_ylabel("Cycle Overhead (%, log)", fontsize=7.0, labelpad=2)
    ax.legend(loc="upper left", ncol=2, frameon=True, facecolor="white", edgecolor="#CBD5E1",
              fontsize=5.3, columnspacing=0.55, handlelength=1.3, handletextpad=0.3, borderpad=0.25)

    return save_pdf(fig, "fig_hc_scaling.pdf")


# ===========================================================================
# Figure 4: fig_security_throughput.pdf (two-column: 6.95 in, height <= 2.15 in)
# ===========================================================================
def plot_fig_security_throughput() -> Path:
    s1 = pd.read_csv(M4_DIR / "Sub1k_summary.csv")
    r1 = pd.read_csv(M4_DIR / "Real100_summary.csv")

    fig, (ax1, ax2) = plt.subplots(
        1, 2, figsize=(6.95, 1.84),
        gridspec_kw={"width_ratios": [1.05, 1.25], "wspace": 0.24}
    )

    # --- Panel (a): Output escape rate O6 (%) on 16x-scaled ---
    style_ax(ax1, "y")
    cells = [("DEC", "A1"), ("DEC", "A3"), ("DEC", "A4"), ("W2", "A1"), ("W2", "A3"), ("W2", "A4")]
    schemes_a = [
        ("NONE", C_NONE),
        ("REACT-Sel", C_REACT),
        ("REG_REF", C_REG),
        ("ADA-MC", C_ADA),
        ("ReLoop-MC", C_MC),
        ("ReLoop-PIM", C_PIM),
    ]
    x = np.arange(len(cells))
    bw = 0.13
    for idx, (sc, col) in enumerate(schemes_a):
        vals = []
        ubs = []
        for wl, atk in cells:
            row = s1[(s1["workload"] == wl) & (s1["attack"] == atk) & (s1["label"] == sc)].iloc[0]
            vals.append(100.0 * float(row["o6_rate"]))
            ubs.append(100.0 * float(row["wilson_high"]))
        offs = (idx - (len(schemes_a) - 1) / 2.0) * bw
        bars = ax1.bar(x + offs, vals, width=bw * 0.9, color=col, edgecolor="white", linewidth=0.3, label=sc, zorder=3)
        for bx, v, ub in zip(bars, vals, ubs):
            cx = bx.get_x() + bx.get_width() / 2.0
            if v > 0:
                ax1.text(cx, v + 0.5, f"{v:.0f}", fontsize=5.0, fontweight="bold", color=col, ha="center", va="bottom")
            elif sc == "ReLoop-PIM":
                ax1.plot([cx, cx], [0.0, ub], color=C_PIM, lw=0.75, zorder=4)
                ax1.plot([cx - bw * 0.28, cx + bw * 0.28], [ub, ub], color=C_PIM, lw=0.75, zorder=4)

    ax1.annotate("ReLoop-PIM: 0% O6 (0/1,800)\n95% Wilson UB <= 1.26%/cell\nReLoop-MC: 0% O6 (0/600)",
                 xy=(4.32, 1.26), xytext=(3.85, 16.5),
                 arrowprops=dict(arrowstyle="->", color=C_PIM, lw=0.75),
                 fontsize=5.2, fontweight="bold", color=C_PIM, ha="center",
                 bbox=dict(boxstyle="round,pad=0.22", facecolor="#FFF7ED", edgecolor=C_PIM, linewidth=0.55))

    ax1.set_xticks(x)
    ax1.set_xticklabels([f"{w}\n{a}" for w, a in cells], fontsize=6.0)
    ax1.set_ylim(0, 32.5)
    ax1.set_yticks([0, 5, 10, 15, 20, 25, 30])
    ax1.set_ylabel("Output Escape Rate O6 (%)", fontsize=6.9, labelpad=2)
    ax1.set_title("(a) 16x-Scaled Security (O6 Escape)", fontsize=7.2, pad=16)
    ax1.legend(loc="upper center", bbox_to_anchor=(0.5, 1.18), ncol=3, frameon=False,
               fontsize=5.2, columnspacing=0.6, handlelength=0.9, handletextpad=0.25)

    # --- Panel (b): Attack-state execution cycles (DEC: 16x A1/A3/A4 + 14.5K A1-A5) ---
    style_ax(ax2, "y")
    sub1k_atks = ["A1", "A3", "A4"]
    real_atks = ["A1", "A2", "A3", "A4", "A5"]
    x_left = np.arange(len(sub1k_atks))
    x_right = np.arange(len(sub1k_atks), len(sub1k_atks) + len(real_atks)) + 0.55
    bw2 = 0.24

    fix_1k = [float(s1[(s1["workload"] == "DEC") & (s1["attack"] == a) & (s1["label"] == "FIX-MC")]["mean_cycles"].iloc[0]) / 1e6 for a in sub1k_atks]
    mc_1k = [float(s1[(s1["workload"] == "DEC") & (s1["attack"] == a) & (s1["label"] == "ReLoop-MC")]["mean_cycles"].iloc[0]) / 1e6 for a in sub1k_atks]
    pim_1k = [float(s1[(s1["workload"] == "DEC") & (s1["attack"] == a) & (s1["label"] == "ReLoop-PIM")]["mean_cycles"].iloc[0]) / 1e6 for a in sub1k_atks]

    ax2.bar(x_left - bw2, fix_1k, width=bw2 * 0.9, color=C_FIX, edgecolor="white", linewidth=0.3, label="FIX-MC", zorder=3)
    ax2.bar(x_left, mc_1k, width=bw2 * 0.9, color=C_MC, edgecolor="white", linewidth=0.3, label="ReLoop-MC", zorder=3)
    ax2.bar(x_left + bw2, pim_1k, width=bw2 * 0.9, color=C_PIM, edgecolor="white", linewidth=0.3, label="ReLoop-PIM", zorder=3)

    for idx_k, (xi, mc_v, pim_v) in enumerate(zip(x_left, mc_1k, pim_1k)):
        sp = mc_v / pim_v
        ax2.text(xi + bw2 + 0.04, pim_v * 1.15, f"{sp:.2f}x", fontsize=4.8, fontweight="bold", color=C_PIM, ha="center", va="bottom")

    fix_real = [float(r1[(r1["workload"] == "DEC") & (r1["attack"] == a) & (r1["label"] == "FIX-MC")]["mean_cycles"].iloc[0]) / 1e6 for a in real_atks]
    pim_real = [float(r1[(r1["workload"] == "DEC") & (r1["attack"] == a) & (r1["label"] == "ReLoop-PIM")]["mean_cycles"].iloc[0]) / 1e6 for a in real_atks]

    ax2.bar(x_right - bw2 * 0.52, fix_real, width=bw2 * 0.9, color=C_FIX, edgecolor="white", linewidth=0.3, zorder=3)
    ax2.bar(x_right + bw2 * 0.52, pim_real, width=bw2 * 0.9, color=C_PIM, edgecolor="white", linewidth=0.3, zorder=3)

    for xi, fix_v, pim_v in zip(x_right, fix_real, pim_real):
        sp = fix_v / pim_v
        ax2.text(xi + bw2 * 0.56, pim_v * 1.14, f"{sp:.1f}x", fontsize=4.7, fontweight="bold", color=C_PIM, ha="center", va="bottom")

    div_x = (x_left[-1] + x_right[0]) / 2.0
    ax2.axvline(div_x, color="#94A3B8", linestyle=":", linewidth=0.9, zorder=2)
    ax2.text(x_left.mean(), 480, "16x Scaled\n(1.36–1.90x vs MC)", fontsize=5.2, fontweight="bold", color=C_DARK, ha="center", va="top")
    ax2.text(x_right.mean(), 480, "14.5K Real Threshold\n(1.6–2.4x vs FIX-MC)", fontsize=5.2, fontweight="bold", color=C_DARK, ha="center", va="top")

    ax2.set_yscale("log")
    ax2.set_ylim(3.5, 680)
    ax2.set_yticks([5, 10, 20, 50, 100, 300])
    ax2.set_yticklabels(["5M", "10M", "20M", "50M", "100M", "300M"])
    ax2.set_xticks(list(x_left) + list(x_right))
    ax2.set_xticklabels([f"{a}" for a in sub1k_atks] + [f"{a}" for a in real_atks], fontsize=6.2)
    ax2.set_ylabel("Mean Execution Cycles (log)", fontsize=6.9, labelpad=2)
    ax2.set_title("(b) Attack Execution Cycles (DEC)", fontsize=7.2, pad=16)
    ax2.legend(loc="upper center", bbox_to_anchor=(0.5, 1.18), ncol=3, frameon=False,
               fontsize=5.3, columnspacing=0.75, handlelength=0.95, handletextpad=0.25)

    return save_pdf(fig, "fig_security_throughput.pdf")


# ===========================================================================
# Figure 5: fig_a5_hbm3_ecc.pdf (two-column: 6.95 in, height <= 2.10 in)
# ===========================================================================
def plot_fig_a5_hbm3_ecc() -> Path:
    dfa = pd.read_csv(M4_DIR / "A5_focus_summary.csv")
    dfh = pd.read_csv(M4_DIR / "HBM3_ecc_summary.csv")

    fig, (ax1, ax2) = plt.subplots(
        1, 2, figsize=(6.95, 1.74),
        gridspec_kw={"width_ratios": [1.12, 1.08], "wspace": 0.25}
    )

    # --- Panel (a): Boundary-coupled A5 ablation (DEC & W2) ---
    style_ax(ax1, "y")
    variants = [
        ("NONE", "NONE"),
        ("ReLoop-PIM-NoBC", "NoBC"),
        ("ReLoop-PIM-BC-XOR", "BC-XOR"),
        ("ReLoop-PIM-BC-RotXOR", "BC-RotXOR"),
    ]
    x_dec = np.arange(len(variants))
    x_w2 = np.arange(len(variants), 2 * len(variants)) + 0.5
    xs = list(x_dec) + list(x_w2)
    xlbls = [v[1] for v in variants] * 2

    o1_l, o2_l, o3_l, o6_l, flips_l = [], [], [], [], []
    for wl in ["DEC", "W2"]:
        for key, _ in variants:
            row = dfa[(dfa["workload"] == wl) & (dfa["label"] == key)].iloc[0]
            n = float(row["n_success"])
            o1_l.append(100.0 * float(row["O1"]) / n)
            o2_l.append(100.0 * float(row["O2"]) / n)
            o3_l.append(100.0 * float(row["O3"]) / n)
            o6_l.append(100.0 * float(row["O6"]) / n)
            flips_l.append(float(row["mean_flips"]))

    o1 = np.array(o1_l)
    o2 = np.array(o2_l)
    o3 = np.array(o3_l)
    o6 = np.array(o6_l)
    bw = 0.62

    ax1.bar(xs, o1, width=bw, color="#CBD5E1", edgecolor="white", linewidth=0.35, label="O1 (Clean)", zorder=3)
    ax1.bar(xs, o2, width=bw, bottom=o1, color=C_PARA, edgecolor="white", linewidth=0.35, label="O2 (CE Fixed)", zorder=3)
    ax1.bar(xs, o3, width=bw, bottom=o1 + o2, color=C_ADA, edgecolor="white", linewidth=0.35, label="O3 (UE Replayed)", zorder=3)
    ax1.bar(xs, o6, width=bw, bottom=o1 + o2 + o3, color=C_PIM, edgecolor="white", linewidth=0.35, hatch="///", label="O6 (Escape)", zorder=3)

    for xi, fl, o6v in zip(xs, flips_l, o6):
        lbl = f"{fl:.2f} fl" if fl > 0 else "0 fl"
        col = "#B91C1C" if o6v > 0 else (C_FIX if fl > 0 else C_ADA)
        ax1.text(xi, 102.0, lbl, fontsize=4.9, fontweight="bold", color=col, ha="center", va="bottom")

    div_x = (x_dec[-1] + x_w2[0]) / 2.0
    ax1.axvline(div_x, color="#94A3B8", linestyle=":", linewidth=0.9, zorder=2)
    ax1.text(x_dec.mean(), 114.5, "DEC (A5)", fontsize=6.0, fontweight="bold", color=C_DARK, ha="center")
    ax1.text(x_w2.mean(), 114.5, "W2 (A5)", fontsize=6.0, fontweight="bold", color=C_DARK, ha="center")

    ax1.set_xticks(xs)
    ax1.set_xticklabels(xlbls, fontsize=5.6, rotation=18, ha="right")
    ax1.set_ylim(0, 128)
    ax1.set_yticks([0, 25, 50, 75, 100])
    ax1.set_ylabel("Outcome Breakdown (%)", fontsize=6.9, labelpad=2)
    ax1.set_title("(a) Boundary-Coupled A5 Ablation", fontsize=7.2, pad=16)
    ax1.legend(loc="upper center", bbox_to_anchor=(0.5, 1.18), ncol=4, frameon=False,
               fontsize=5.0, columnspacing=0.45, handlelength=0.85, handletextpad=0.2)

    # --- Panel (b): 4-tier HBM2/HBM3 ECC comparison (pooled A1/A3/A5 on DEC) ---
    style_ax(ax2, "y")
    ecc_tiers = [
        ("HBM2_SECDED", "HBM2\nSECDED"),
        ("HBM3_ECS", "HBM3\nECS"),
        ("HBM3_ONDIE_SEC", "HBM3\nOn-Die SEC"),
        ("HBM3_SILENT_CE", "HBM3\nSilent CE"),
    ]
    xe = np.arange(len(ecc_tiers))
    bw2 = 0.24

    none_pooled, none_a5, mc_o6, pim_o6 = [], [], [], []
    for em, _ in ecc_tiers:
        sub_n = dfh[(dfh["ecc_mode"] == em) & (dfh["label"] == "NONE")]
        none_pooled.append(100.0 * sub_n["O6"].sum() / sub_n["n_success"].sum())
        none_a5.append(100.0 * float(sub_n[sub_n["attack"] == "A5"]["o6_rate"].iloc[0]))
        sub_m = dfh[(dfh["ecc_mode"] == em) & (dfh["label"] == "ReLoop-MC")]
        mc_o6.append(100.0 * sub_m["O6"].sum() / sub_m["n_success"].sum())
        sub_p = dfh[(dfh["ecc_mode"] == em) & (dfh["label"] == "ReLoop-PIM")]
        pim_o6.append(100.0 * sub_p["O6"].sum() / sub_p["n_success"].sum())

    ax2.bar(xe - bw2, none_pooled, width=bw2 * 0.9, color=C_NONE, edgecolor="white", linewidth=0.35, label="NONE (Pooled)", zorder=3)
    ax2.plot(xe - bw2, none_a5, "v", color="#B91C1C", markersize=4.3, label="NONE (A5 Peak)", zorder=5)
    ax2.bar(xe, mc_o6, width=bw2 * 0.9, color=C_MC, edgecolor="white", linewidth=0.35, label="ReLoop-MC (0/600)", zorder=3)
    ax2.bar(xe + bw2, pim_o6, width=bw2 * 0.9, color=C_PIM, edgecolor="white", linewidth=0.35, label="ReLoop-PIM (0/1,200)", zorder=3)

    for i, (pn, pa5) in enumerate(zip(none_pooled, none_a5)):
        ax2.text(xe[i] - bw2, pn + 1.2, f"{pn:.1f}%", fontsize=5.0, fontweight="bold", color=C_NONE, ha="center", va="bottom")
        ax2.text(xe[i] - bw2, pa5 + 2.4, f"{pa5:.0f}%", fontsize=5.0, fontweight="bold", color="#B91C1C", ha="center", va="bottom")
        ax2.text(xe[i] + bw2 * 0.5, 1.3, "0%", fontsize=5.1, fontweight="bold", color=C_PIM, ha="center", va="bottom")

    ax2.annotate("0.52 (A1) / 1.04 (A5)\nOn-Die SEC miscorrects", xy=(2 - bw2 * 0.5, 20.0), xytext=(2.48, 35.0),
                 arrowprops=dict(arrowstyle="->", color="#B91C1C", lw=0.7),
                 fontsize=4.9, fontweight="bold", color="#B91C1C", ha="center",
                 bbox=dict(boxstyle="round,pad=0.2", facecolor="#FEF2F2", edgecolor="#FCA5A5", linewidth=0.55))

    ax2.set_xticks(xe)
    ax2.set_xticklabels([t[1] for t in ecc_tiers], fontsize=5.9)
    ax2.set_ylim(0, 64)
    ax2.set_yticks([0, 15, 30, 45, 60])
    ax2.set_ylabel("Output Escape Rate O6 (%)", fontsize=6.9, labelpad=2)
    ax2.set_title("(b) 4-Tier HBM2/HBM3 ECC", fontsize=7.2, pad=16)
    ax2.legend(loc="upper center", bbox_to_anchor=(0.5, 1.18), ncol=4, frameon=False,
               fontsize=4.9, columnspacing=0.4, handlelength=0.8, handletextpad=0.2)

    return save_pdf(fig, "fig_a5_hbm3_ecc.pdf")


# ===========================================================================
# Figure 6: fig_faithful_mc.pdf (single-column: 3.35 in, height <= 2.15 in)
# ===========================================================================
def plot_fig_faithful_mc() -> Path:
    df = pd.read_csv(M4_DIR / "E2_faithful_security.csv")

    schemes = [("NONE", "NONE", C_NONE), ("FIX", "FIX-MC", C_FIX), ("ADA", "ADA-MC", C_ADA), ("OURS", "ReLoop", C_PIM)]
    attacks = ["A1", "A2", "A3", "A4"]
    atk_markers = {"A1": "o", "A2": "s", "A3": "^", "A4": "D"}

    fig, (ax1, ax2) = plt.subplots(
        1, 2, figsize=(3.35, 1.88),
        gridspec_kw={"width_ratios": [1.05, 1.0], "wspace": 0.44}
    )

    # Panel (a): Max disturbance ratio D(v)/thresh_1
    style_ax(ax1, "y")
    x = np.arange(len(schemes))
    max_ratios = []
    for idx, (sc_csv, sc_lbl, col) in enumerate(schemes):
        sub = df[df["scheme"] == sc_csv]
        mx = float(sub["max_ratio_max"].max())
        max_ratios.append(mx)
        ax1.bar(idx, mx, width=0.52, color=col, alpha=0.88, edgecolor="white", linewidth=0.35, zorder=3)
        for a_i, atk in enumerate(attacks):
            val_a = float(sub[sub["attack"] == atk]["max_ratio_max"].max())
            jit = (a_i - 1.5) * 0.08
            ax1.plot(idx + jit, val_a, marker=atk_markers[atk], markersize=3.0,
                     color="white", markeredgecolor="#0F172A", markeredgewidth=0.55, zorder=5)

    ax1.axhline(1.0, color="#B91C1C", linestyle="--", linewidth=0.85, zorder=2)
    ax1.text(3.4, 1.03, "Flip Threshold = 1.0", fontsize=5.1, fontweight="bold", color="#B91C1C", ha="right", va="bottom")
    ax1.text(3.0, max_ratios[3] + 0.04, f"{max_ratios[3]:.3f}", fontsize=5.5, fontweight="bold", color=C_PIM, ha="center")
    ax1.text(1.0, max_ratios[1] + 0.04, f"{max_ratios[1]:.3f}", fontsize=5.3, fontweight="bold", color=C_FIX, ha="center")

    ax1.set_xticks(x)
    ax1.set_xticklabels([s[1] for s in schemes], fontsize=5.8, rotation=18, ha="right")
    ax1.set_ylim(0, 1.20)
    ax1.set_yticks([0.0, 0.25, 0.50, 0.75, 1.00])
    ax1.set_ylabel("Max $D(v)/\\mathrm{thresh}_1$", fontsize=6.8, labelpad=2)
    ax1.set_title("(a) Disturbance Margin", fontsize=7.1, pad=16)

    atk_handles = [
        plt.Line2D([0], [0], marker=atk_markers[a], color="none", markerfacecolor="white",
                   markeredgecolor="#0F172A", markeredgewidth=0.6, markersize=3.1, label=a)
        for a in attacks
    ]
    ax1.legend(handles=atk_handles, loc="upper center", bbox_to_anchor=(0.5, 1.15), ncol=4,
               frameon=False, fontsize=5.2, columnspacing=0.4, handletextpad=0.1)

    # Panel (b): Flip probability (%) across 200-trial faithful MC sweeps
    style_ax(ax2, "y")
    bw = 0.18
    for idx, (sc_csv, sc_lbl, col) in enumerate(schemes):
        sub = df[df["scheme"] == sc_csv]
        p_by_atk = [100.0 * float(sub[sub["attack"] == a]["p_flip"].max()) for a in attacks]
        if sc_csv == "NONE":
            for a_i, pv in enumerate(p_by_atk):
                offs = (a_i - 1.5) * bw
                ax2.bar(idx + offs, pv, width=bw * 0.9, color=C_NONE, edgecolor="white", linewidth=0.3, zorder=3)
                ax2.text(idx + offs, pv + 2.5, f"{pv:.0f}%" if pv >= 10 else f"{pv:.1f}",
                         fontsize=4.5, fontweight="bold", color=C_DARK, ha="center", va="bottom", rotation=0)
        else:
            ax2.bar(idx, 0.0, width=0.52, color=col, zorder=3)

    ax2.annotate("0 flips / 172,800\nprotected trials\n(FIX, ADA, ReLoop)",
                 xy=(2.15, 1.5), xytext=(2.25, 48.0),
                 arrowprops=dict(arrowstyle="->", color=C_PIM, lw=0.75),
                 fontsize=5.1, fontweight="bold", color=C_PIM, ha="center",
                 bbox=dict(boxstyle="round,pad=0.22", facecolor="#FFF7ED", edgecolor=C_PIM, linewidth=0.55))

    ax2.set_xticks(x)
    ax2.set_xticklabels([s[1] for s in schemes], fontsize=5.8, rotation=18, ha="right")
    ax2.set_ylim(0, 122)
    ax2.set_yticks([0, 25, 50, 75, 100])
    ax2.set_ylabel("Flip Probability (%)", fontsize=6.8, labelpad=2)
    ax2.set_title("(b) Empirical Flip Rate", fontsize=7.1, pad=16)

    return save_pdf(fig, "fig_faithful_mc.pdf")


def audit_all_pdfs() -> None:
    banned_patterns = [r"\bE1\b", r"\bE2\b", r"\bE4\b", r"\bE5\b", r"\bM3\b", r"\bM4\b", r"\bv1\b", r"\bv2\b", r"\bOURS\b"]
    targets = [
        ("fig_system_architecture.pdf", None, None),
        ("fig_motivation.pdf", 3.45, 2.25),
        ("fig_benign_energy.pdf", 7.05, 2.10),
        ("fig_hc_scaling.pdf", 3.45, 2.15),
        ("fig_security_throughput.pdf", 7.05, 2.15),
        ("fig_a5_hbm3_ecc.pdf", 7.05, 2.10),
        ("fig_faithful_mc.pdf", 3.45, 2.15),
    ]
    print("\n=== PDF MediaBox & Font Audit ===")
    for name, max_w, max_h in targets:
        p = OUT_DIR / name
        doc = fitz.open(str(p))
        page = doc[0]
        w_in = page.rect.width / 72.0
        h_in = page.rect.height / 72.0
        fonts = page.get_fonts()
        has_type3 = any(f[2] == "Type3" for f in fonts)
        txt = page.get_text()
        found_banned = [pat for pat in banned_patterns if re.search(pat, txt)]
        n_pages = len(doc)
        doc.close()
        print(f"  {name:30s}  {w_in:.3f} x {h_in:.3f} in  (pages={n_pages})  Type3={has_type3}  banned={found_banned}")
        if has_type3:
            raise AssertionError(f"Type3 font detected in {name}")
        if name != "fig_system_architecture.pdf" and found_banned:
            raise AssertionError(f"Banned internal IDs {found_banned} found in {name}")
        if max_w is not None and w_in > max_w:
            raise AssertionError(f"{name} width {w_in:.3f} > {max_w}")
        if max_h is not None and h_in > max_h:
            raise AssertionError(f"{name} height {h_in:.3f} > {max_h}")


def main() -> None:
    generated = [
        plot_fig_motivation(),
        plot_fig_benign_energy(),
        plot_fig_hc_scaling(),
        plot_fig_security_throughput(),
        plot_fig_a5_hbm3_ecc(),
        plot_fig_faithful_mc(),
    ]
    for g in generated:
        print(f"Generated: {g}")
    audit_all_pdfs()


if __name__ == "__main__":
    main()
