"""
plot_clean_early.py: Generates the 8 publication-grade figures for ReLoop (ISCA/HPCA/MICRO/DSN standard).
Reads REAL CSV data from phase3_exp/results/ with ZERO fabricated or hardcoded data arrays.
"""

from __future__ import annotations

import csv
import os
from pathlib import Path
from typing import Dict, List, Tuple

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.patches as patches
import matplotlib.lines as lines
import numpy as np

# Configure standard fonts and styles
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
    "axes.spines.top": False,
    "axes.spines.right": False,
    "grid.color": "#E2E8F0",
    "grid.linestyle": "--",
    "grid.linewidth": 0.45,
})

BASE_DIR = Path(r"f:\2026summer\Rowhammer-main")
CLEAN_FIG_DIR = BASE_DIR / "phase3_exp" / "figures_clean"
LATEX_PDF_DIR = BASE_DIR / "reloop_dsn_latex_framework" / "reloop_dsn_paper" / "figures" / "pdf"
RESULTS_DIR = BASE_DIR / "phase3_exp" / "results"

CLEAN_FIG_DIR.mkdir(parents=True, exist_ok=True)
LATEX_PDF_DIR.mkdir(parents=True, exist_ok=True)

# Okabe-Ito Palette & Hatches
PALETTE = {
    "NONE": "#5A5A5A",
    "REACT": "#E69F00",
    "PARA": "#56B4E9",
    "FIX": "#0072B2",
    "ADA": "#009E73",
    "OURS": "#D55E00",
    "ReLoop": "#D55E00",
    "ReLoop*": "#D55E00",
    "RELOOP": "#D55E00",
    "RELOOP*": "#D55E00",
}
HATCHES = {
    "NONE": "",
    "REACT": "..",
    "PARA": "\\\\",
    "FIX": "//",
    "ADA": "xx",
    "OURS": "",
    "ReLoop": "",
    "ReLoop*": "",
    "RELOOP": "",
    "RELOOP*": "",
}

WORKLOAD_ORDER = ["W1", "W2", "W4", "GEMV", "DEC"]

def scheme_color(name: str) -> str:
    return PALETTE.get(name, "#5A5A5A")

def save_fig(fig, filename: str) -> None:
    pdf_path = CLEAN_FIG_DIR / filename
    png_path = CLEAN_FIG_DIR / filename.replace(".pdf", ".png")
    fig.savefig(pdf_path, format="pdf", dpi=300, bbox_inches="tight", pad_inches=0.03)
    fig.savefig(png_path, format="png", dpi=300, bbox_inches="tight", pad_inches=0.03)
    plt.close(fig)
    
    # Copy PDF to LaTeX framework
    lat_pdf = LATEX_PDF_DIR / filename
    import shutil
    shutil.copy(pdf_path, lat_pdf)
    print(f"Generated and copied: {filename}")

def _read_csv(path: Path) -> List[dict]:
    if not path.exists():
        raise FileNotFoundError(f"Required CSV not found: {path}")
    with path.open(newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))

# ==========================================
# 1. fig1_system_closed_loop.pdf
# ==========================================
def generate_fig1():
    fig, ax = plt.subplots(figsize=(7.16, 2.45))
    ax.axis("off")
    ax.set_xlim(0, 100)
    ax.set_ylim(0, 36)

    # Left Box: Storage-Side Adaptive Remapper
    box_left = patches.FancyBboxPatch((0.6, 6.5), 31.6, 27.0, boxstyle="round,pad=0.4,rounding_size=1.2",
                                     facecolor="#F0F6FC", edgecolor="#0072B2", linewidth=1.2)
    ax.add_patch(box_left)
    ax.text(16.4, 31.2, "Storage-Side Adaptive Remapper", fontsize=6.4, fontweight="bold", color="#0072B2", ha="center")
    ax.text(1.8, 26.8, "• Misra-Gries (16x15, E=1024, f_th=1/16)", fontsize=5.2, color="#1F2937")
    ax.text(1.8, 22.4, "• Shared 16-Bank XOR (256 reg x 64 rows)", fontsize=5.2, color="#1F2937")
    ax.text(1.8, 18.0, "• L0/L1/L2 Periods (r0=1395, r1=103) [C1]", fontsize=5.2, color="#1F2937")
    ax.text(1.8, 13.6, "• Scrub-on-Move clears 1-bit CEs [C3]", fontsize=5.2, color="#0072B2", fontweight="bold")

    # Center Box: HBM2-PIM Pseudo-Channel
    box_mid = patches.FancyBboxPatch((35.4, 6.5), 28.0, 27.0, boxstyle="round,pad=0.4,rounding_size=1.2",
                                    facecolor="#F8FAFC", edgecolor="#475569", linewidth=1.2)
    ax.add_patch(box_mid)
    ax.text(49.4, 31.2, "HBM2-PIM Pseudo-Channel", fontsize=6.4, fontweight="bold", color="#475569", ha="center")
    ax.text(36.5, 25.8, "• 16 Banks (Lockstep 8-Even/Odd AB)", fontsize=5.2, color="#1F2937")
    ax.text(36.5, 20.6, "• 4-BG Queued Swap + SECDED(72,64)", fontsize=5.2, color="#1F2937")
    ax.text(36.5, 15.4, "• Read CE -> L1 / L2 repair [C2]", fontsize=5.2, color="#D55E00", fontweight="bold")

    # Right Box: Compute-Side Selective Recovery
    box_right = patches.FancyBboxPatch((66.6, 6.5), 32.8, 27.0, boxstyle="round,pad=0.4,rounding_size=1.2",
                                      facecolor="#F2FBF7", edgecolor="#009E73", linewidth=1.2)
    ax.add_patch(box_right)
    ax.text(83.0, 31.2, "Compute-Side Selective Recovery", fontsize=6.4, fontweight="bold", color="#009E73", ha="center")
    ax.text(67.8, 26.8, "• Async Page/CW Queue (Delay Δ)", fontsize=5.2, color="#1F2937")
    ax.text(67.8, 22.4, "• Freeze-on-Arrival Gate (HELD/PUB)", fontsize=5.2, color="#1F2937")
    ax.text(67.8, 18.0, "• Tile Ledger & Policy B2 (UE replay)", fontsize=5.2, color="#1F2937")
    ax.text(67.8, 13.6, "• mapping_epoch aligns B2 & MC [C4]", fontsize=5.2, color="#009E73", fontweight="bold")

    # Arrows in gaps 32.6 -> 35.0 and 63.8 -> 66.2 at y=20
    ax.annotate("", xy=(35.0, 20), xytext=(32.6, 20), arrowprops=dict(arrowstyle="->", color="#0072B2", lw=1.2))
    ax.annotate("", xy=(66.2, 20), xytext=(63.8, 20), arrowprops=dict(arrowstyle="->", color="#009E73", lw=1.2))

    # Bottom 4 pill badges
    badges = [
        (1.0, 22.5, "[C1] g: 1.5->1.1 (-27% L1)"),
        (25.0, 23.5, "[C2] Read-Path CE Trigger"),
        (50.0, 22.5, "[C3] Inline Scrub-on-Move"),
        (74.0, 25.0, "[C4] mapping_epoch Sync")
    ]
    for bx, bw, btxt in badges:
        p = patches.FancyBboxPatch((bx, 0.8), bw, 3.6, boxstyle="round,pad=0.25", facecolor="#D55E00", edgecolor="none")
        ax.add_patch(p)
        ax.text(bx + bw/2, 2.6, btxt, fontsize=5.4, color="white", fontweight="bold", ha="center", va="center")

    save_fig(fig, "fig1_system_closed_loop.pdf")

# ==========================================
# 2. fig2_e1_characterization.pdf
# ==========================================
def generate_fig2():
    benign_csv = RESULTS_DIR / "E1_benign_profile.csv"
    flips_csv = RESULTS_DIR / "E1_attack_flips.csv"
    
    rows_b = _read_csv(benign_csv)
    rows_f = _read_csv(flips_csv)
    
    grouped_b = {}
    for r in rows_b:
        if r.get("status") == "FAILED" or str(r.get("partial", "")).lower() == "true":
            continue
        grouped_b.setdefault(r["workload"], []).append(r)
        
    points = {}
    for w_name, items in grouped_b.items():
        points[w_name] = {
            "f_max": max(float(i["f_max"]) for i in items),
            "f_p99": max(float(i["f_p99"]) for i in items),
        }
        
    present = []
    mode_points = {}
    for mode in ["streaming", "reuse"]:
        sel = [r for r in rows_b if r.get("access_mode") == mode and r.get("status") != "FAILED" and str(r.get("partial", "")).lower() != "true"]
        if sel:
            present.append(mode)
            gb = {}
            for r in sel:
                gb.setdefault(r["workload"], []).append(float(r["f_max"]))
            mode_points[mode] = {w: max(vals) for w, vals in gb.items()}
            
    w_names = [w for w in WORKLOAD_ORDER if all(w in mode_points.get(m, {}) for m in present)]
    palette = {"streaming": "#0072B2", "reuse": "#D55E00"}
    labels = {"streaming": "Streaming", "reuse": "Reuse"}
    series = [(labels[mode], [mode_points[mode][w] for w in w_names], palette[mode]) for mode in present]
    
    fig = plt.figure(figsize=(3.48, 3.65))
    outer = fig.add_gridspec(2, 1, height_ratios=[1.65, 1.05], hspace=0.52)
    
    top_grid = outer[0].subgridspec(2, 1, height_ratios=[0.75, 1.95], hspace=0.18)
    ax_top = fig.add_subplot(top_grid[0])
    ax_bot = fig.add_subplot(top_grid[1], sharex=ax_top)
    
    def _plot_bars(axis, width=0.36):
        x = np.arange(len(w_names))
        for index, (label, values, color) in enumerate(series):
            offset = (index - (len(series) - 1) / 2.0) * width
            hatch = "//" if label == "Reuse" else ""
            axis.bar(x + offset, values, width=width * 0.92, color=color, hatch=hatch,
                     edgecolor="white", linewidth=0.35, label=label, zorder=3)
        axis.set_xlim(-0.55, len(w_names) - 0.45)
        
    _plot_bars(ax_top)
    _plot_bars(ax_bot)
    
    ax_top.set_ylim(0.105, 0.158)
    ax_top.set_yticks([0.12, 0.14])
    ax_top.spines["bottom"].set_visible(False)
    ax_top.tick_params(bottom=False, labelbottom=False)
    
    ax_bot.set_ylim(0.0, 0.078)
    ax_bot.set_yticks([0.0, 0.02, 0.04, 0.06])
    ax_bot.axhline(0.0625, color="#000000", linestyle="--", lw=0.7, zorder=1)
    ax_bot.text(len(w_names) - 0.55, 0.0625, "f_th=1/16", fontsize=6, ha="right", va="bottom")
    ax_bot.axhline(0.02, color="#666666", linestyle=":", lw=0.7, zorder=1)
    
    for shift in (-0.007, 0.007):
        ax_top.plot((-0.010 + shift, 0.010 + shift), (0.0, 0.05), transform=ax_top.transAxes, color="#000000", clip_on=False, linewidth=0.8, zorder=5)
    for shift in (-0.007, 0.007):
        ax_bot.plot((-0.010 + shift, 0.010 + shift), (0.95, 1.0), transform=ax_bot.transAxes, color="#000000", clip_on=False, linewidth=0.8, zorder=5)
        
    ax_bot.set_xticks(np.arange(len(w_names)))
    ax_bot.set_xticklabels(w_names, fontsize=7)
    ax_bot.set_ylabel("(a) Row share f_max", fontsize=8)
    ax_top.legend(frameon=False, fontsize=6, loc="upper left")
    
    if "W4" in w_names:
        w4_idx = w_names.index("W4")
        reuse_vals = mode_points.get("reuse", {})
        if "W4" in reuse_vals:
            ax_top.annotate(f"{reuse_vals['W4']:.3f}", xy=(w4_idx + 0.18, reuse_vals["W4"]),
                            xytext=(w4_idx, 0.145), ha="center", fontsize=6,
                            arrowprops=dict(arrowstyle="->", lw=0.5))
                            
    bot_grid = outer[1].subgridspec(1, 2, wspace=0.42)
    ax_c1 = fig.add_subplot(bot_grid[0])
    ax_c2 = fig.add_subplot(bot_grid[1])
    
    scale_1_0 = [r for r in rows_f if float(r.get("scale", 1.0)) == 1.0]
    scale_0_0625 = [r for r in rows_f if float(r.get("scale", 1.0)) < 0.1]
    
    if scale_1_0:
        xs1 = [0.0] + [float(r["act_ordinal"]) / 1000.0 for r in scale_1_0]
        ys1 = [0] + [int(r["cumulative_flips"]) for r in scale_1_0]
        ax_c1.step(xs1, ys1, where="post", color="#0072B2", lw=1.2)
        ax_c1.plot(xs1[1:], ys1[1:], linestyle="none", marker="o", color="#0072B2", ms=3)
    ax_c1.set_xlabel("ACTs (x10^3, 14.5K)", fontsize=7)
    ax_c1.set_ylabel("(b) Flips", fontsize=7)
    ax_c1.set_yticks([0, 1, 2])
    ax_c1.set_ylim(-0.1, 2.45)
    ax_c1.set_xlim(0, 75)
    ax_c1.tick_params(labelsize=6)
    
    if scale_0_0625:
        xs2 = [0.0] + [float(r["act_ordinal"]) / 1000.0 for r in scale_0_0625]
        ys2 = [0] + [int(r["cumulative_flips"]) for r in scale_0_0625]
        ax_c2.step(xs2, ys2, where="post", color="#D55E00", lw=1.2)
        ax_c2.plot(xs2[1:], ys2[1:], linestyle="none", marker="o", color="#D55E00", ms=3)
    ax_c2.set_xlabel("ACTs (x10^3, 1/16)", fontsize=7)
    ax_c2.set_ylabel("(c) Flips", fontsize=7)
    ax_c2.set_yticks([0, 2, 4, 6])
    ax_c2.set_ylim(-0.2, 7.2)
    ax_c2.set_xlim(0, 7.2)
    ax_c2.tick_params(labelsize=6)
    
    save_fig(fig, "fig2_e1_characterization.pdf")

# ==========================================
# 3. fig3r_e3_injections.pdf
# ==========================================
def generate_fig3r():
    seed_csv = RESULTS_DIR / "m2r_g3_seeds" / "E3_multiseed.csv"
    a3_csv = RESULTS_DIR / "m2r_a3_horizon" / "A3_horizon.csv"
    
    seeds = [r for r in _read_csv(seed_csv) if r["status"] == "SUCCESS"]
    a3_rows = [r for r in _read_csv(a3_csv) if r["status"] == "SUCCESS"]
    
    schemes = ["NONE", "FIX", "ADA", "OURS"]
    disp_schemes = ["NONE", "FIX", "ADA", "ReLoop*"]
    attacks = ["A1", "A2", "A4", "A3"]
    
    fig, axes = plt.subplots(1, 2, figsize=(7.16, 2.35))
    width = 0.18
    
    for offset, scheme, disp in zip((-1.5, -0.5, 0.5, 1.5), schemes, disp_schemes):
        rates, peaks, counts = [], [], []
        for attack in attacks:
            if attack == "A3":
                subset = [r for r in a3_rows if r["scheme"] == scheme]
            else:
                subset = [r for r in seeds if r["scheme"] == scheme and r["attack"] == attack]
            if not subset:
                rates.append(0.0)
                peaks.append(0.0)
                counts.append((0, 1))
                continue
            flipped = sum(1 for r in subset if int(r["injections"]) > 0)
            rates.append(flipped / len(subset))
            counts.append((flipped, len(subset)))
            peak_key = "window_peak_ratio" if attack == "A3" and "window_peak_ratio" in subset[0] else "peak_ratio"
            peaks.append(sum(float(r[peak_key]) for r in subset) / len(subset))
            
        xs = np.arange(len(attacks)) + offset * width
        color = scheme_color(scheme)
        hatch = HATCHES.get(scheme, "")
        
        axes[0].bar(xs, rates, width=width, color=color, hatch=hatch, label=disp, edgecolor="#1F2937", lw=0.4, zorder=2)
        axes[1].bar(xs, peaks, width=width, color=color, hatch=hatch, zorder=2)
        
        if scheme == "NONE":
            for x, rate, (flipped, total) in zip(xs, rates, counts):
                axes[0].text(x, max(rate, 0.02) + 0.04, f"{flipped}/{total}", ha="center", va="bottom", fontsize=5.8)
                
    for axis in axes:
        axis.set_xticks(range(len(attacks)))
        axis.set_xticklabels(["A1", "A2", "A4", "A3*"], fontsize=7)
        axis.set_axisbelow(True)
        axis.grid(True, axis="y")
        
    axes[0].set_ylabel("Fraction of runs with injection", fontsize=8)
    axes[0].set_ylim(0, 1.28)
    
    axes[1].axhline(1.0, color="#000000", linestyle="--", linewidth=0.7, zorder=1)
    axes[1].text(0.98, 1.0, "threshold", transform=axes[1].get_yaxis_transform(), va="bottom", ha="right", fontsize=6)
    axes[1].set_ylabel("Mean victim peak D / threshold", fontsize=8)
    axes[1].set_ylim(0, 1.45)
    
    handles, labels = axes[0].get_legend_handles_labels()
    fig.legend(handles, labels, frameon=False, ncol=4, loc="upper center", bbox_to_anchor=(0.55, 1.04))
    
    fig.subplots_adjust(left=0.09, right=0.98, top=0.78, bottom=0.16, wspace=0.28)
    save_fig(fig, "fig3r_e3_injections.pdf")

# ==========================================
# 4. fig3s_swap_sensitivity.pdf
# ==========================================
def generate_fig3s():
    csv_path = RESULTS_DIR / "m2r_swap_sensitivity" / "A1_swap_sensitivity.csv"
    rows = [r for r in _read_csv(csv_path) if r["status"] == "SUCCESS" and r["attack"] == "A1"]
    
    schemes = ["NONE", "FIX", "ADA", "OURS"]
    disp_schemes = ["NONE", "FIX", "ADA", "ReLoop*"]
    panels = [(1147387685, "Seed where NONE injects"), (20261122, "Seed where NONE does not")]
    
    fig, axes = plt.subplots(1, 2, figsize=(7.16, 2.30), sharey=True)
    width = 0.36
    
    for axis, (seed, title) in zip(axes, panels):
        for offset, accounting, hatch in ((-0.5, "model", ""), (0.5, "commands", "//")):
            peaks, injections = [], []
            for scheme in schemes:
                match = next((r for r in rows if int(r["seed"]) == seed and r["scheme"] == scheme and r["swap_accounting"] == accounting), None)
                if match:
                    peaks.append(float(match["peak_ratio"]))
                    injections.append(int(match["injections"]))
                else:
                    peaks.append(0.0)
                    injections.append(0)
            xs = np.arange(len(schemes)) + offset * width
            axis.bar(xs, peaks, width=width, color=[scheme_color(s) for s in schemes],
                     hatch=hatch, edgecolor="#000000", linewidth=0.3, zorder=2)
            for x, height, count in zip(xs, peaks, injections):
                if count:
                    axis.text(x, height + 0.04, str(count), ha="center", va="bottom", fontsize=6)
                    
        axis.axhline(1.0, color="#000000", linestyle="--", linewidth=0.7, zorder=1)
        axis.set_xticks(range(len(schemes)))
        axis.set_xticklabels(disp_schemes, fontsize=7)
        axis.set_title(title, fontsize=8)
        axis.set_axisbelow(True)
        axis.grid(True, axis="y")
        
    axes[0].set_ylabel("Victim peak D / threshold", fontsize=8)
    axes[0].set_ylim(0, 2.15)
    
    from matplotlib.patches import Patch
    fig.legend(
        [Patch(facecolor="#FFFFFF", edgecolor="#000000", label="Swap model"),
         Patch(facecolor="#FFFFFF", edgecolor="#000000", hatch="//", label="ACT only")],
        ["Swap model", "ACT only"], frameon=False, ncol=2, loc="upper center", bbox_to_anchor=(0.55, 1.04)
    )
    
    fig.subplots_adjust(left=0.09, right=0.98, top=0.76, bottom=0.16, wspace=0.16)
    save_fig(fig, "fig3s_swap_sensitivity.pdf")

# ==========================================
# 5. fig4r_e2_disturbance_margin.pdf
# ==========================================
def generate_fig4r():
    csv_path = RESULTS_DIR / "m2r" / "E2_security.csv"
    ns_list = [16, 32, 64, 128, 256, 16384]
    cs_list = [1.5, 2.0, 2.5, 3.0]
    
    rows = [r for r in _read_csv(csv_path) if r["scheme"] != "NONE" and r["status"] == "SUCCESS"]
    grouped = {}
    for r in rows:
        key = (int(r["n"]), float(r["c"]), float(r["g"]), r["scheme"])
        val = float(r["max_ratio_max"])
        grouped[key] = val if key not in grouped else max(grouped[key], val)
        
    panels = [(1.5, "FIX"), (1.5, "ADA"), (1.5, "OURS"), (1.1, "FIX"), (1.1, "ADA"), (1.1, "OURS")]
    disp_names = {"FIX": "FIX", "ADA": "ADA", "OURS": "ReLoop"}
    
    fig = plt.figure(figsize=(7.16, 3.85))
    grid = fig.add_gridspec(2, 3, hspace=0.55, wspace=0.28, left=0.08, right=0.88, top=0.90, bottom=0.12)
    image = None
    
    for index, (margin, scheme) in enumerate(panels):
        axis = fig.add_subplot(grid[index // 3, index % 3])
        values = np.full((len(ns_list), len(cs_list)), np.nan)
        for y, n in enumerate(ns_list):
            for x, c in enumerate(cs_list):
                values[y, x] = grouped.get((n, c, margin, scheme), np.nan)
                
        image = axis.imshow(values, cmap="cividis", vmin=0.0, vmax=1.0, origin="lower", aspect="auto")
        axis.scatter([cs_list.index(2.0)], [ns_list.index(64)], s=28, facecolors="none", edgecolors="#FFFFFF", linewidths=1.2, zorder=4)
        
        if scheme == "FIX" and margin == 1.5:
            axis.annotate("n=64, c=2", xy=(cs_list.index(2.0), ns_list.index(64)), xytext=(6, 6),
                          textcoords="offset points", fontsize=6, color="#FFFFFF", fontweight="bold")
                          
        axis.set_xticks(range(len(cs_list)))
        axis.set_xticklabels(["1.5", "2", "2.5", "3"], fontsize=7)
        axis.set_yticks(range(len(ns_list)))
        axis.set_yticklabels(["16", "32", "64", "128", "256", "16384"] if index % 3 == 0 else [], fontsize=7)
        axis.set_title(f"({chr(ord('a') + index)}) {disp_names[scheme]}, g={margin:g}", fontsize=8.2)
        
        if index >= 3:
            axis.set_xlabel("Swap margin c", fontsize=8)
        if index % 3 == 0:
            axis.set_ylabel("Region size n", fontsize=8)
            
    bar = fig.colorbar(image, ax=fig.axes, fraction=0.025, pad=0.02)
    bar.set_label("Worst-attack D bound / threshold", fontsize=8)
    
    save_fig(fig, "fig4r_e2_disturbance_margin.pdf")

# ==========================================
# 6. fig4r_e2_none_pflip.pdf
# ==========================================
def generate_fig4_none():
    csv_path = RESULTS_DIR / "m2r" / "E2_security.csv"
    rows = [r for r in _read_csv(csv_path) if r["scheme"] == "NONE" and r["status"] == "SUCCESS"]
    
    ns = [16, 64, 256, 16384]
    attacks = ["A1", "A2", "A3", "A4"]
    attack_colors = ["#000000", "#0072B2", "#009E73", "#D55E00"]
    
    fig, axis = plt.subplots(figsize=(3.48, 2.25))
    width = 0.18
    
    for offset, attack, color in zip((-1.5, -0.5, 0.5, 1.5), attacks, attack_colors):
        xs, ys, lows, highs = [], [], [], []
        for index, n in enumerate(ns):
            match = next((r for r in rows if int(r["n"]) == n and r["attack"] == attack), None)
            if match:
                p = float(match["p_flip"])
                xs.append(index + offset * width)
                ys.append(p)
                lows.append(max(0.0, p - float(match["p_flip_low"])))
                highs.append(max(0.0, float(match["p_flip_high"]) - p))
        if ys:
            axis.bar(xs, ys, width=width, color=color, label=attack, zorder=2, edgecolor="#1F2937", lw=0.3)
            axis.errorbar(xs, ys, yerr=[lows, highs], fmt="none", ecolor="#000000", elinewidth=0.6, capsize=1.5, zorder=3)
            
    axis.set_xticks(range(len(ns)))
    axis.set_xticklabels(["16", "64", "256", "16384"], fontsize=7)
    axis.set_ylim(0, 1.12)
    axis.set_xlabel("Region size n", fontsize=8)
    axis.set_ylabel("P_flip (1 refresh window)", fontsize=8)
    axis.legend(frameon=False, ncol=4, loc="upper center", bbox_to_anchor=(0.5, 1.18), fontsize=6.3)
    axis.set_axisbelow(True)
    axis.grid(True, axis="y")
    
    fig.subplots_adjust(left=0.12, right=0.98, top=0.82, bottom=0.18)
    save_fig(fig, "fig4r_e2_none_pflip.pdf")

# ==========================================
# 7. fig5r_e4_sustained_overhead.pdf
# ==========================================
def generate_fig5r():
    csv_path = RESULTS_DIR / "m2r" / "E4_overhead.csv"
    rows = [r for r in _read_csv(csv_path) if r["status"] == "SUCCESS"]
    
    schemes = ["PARA", "FIX", "ADA", "OURS"]
    disp_schemes = ["PARA", "FIX", "ADA", "ReLoop*"]
    workloads = ["W2", "GEMV", "DEC"]
    modes = [("streaming", "Streaming Access Mode"), ("reuse", "Reuse Access Mode")]
    
    fig, axes = plt.subplots(1, 2, figsize=(7.16, 2.25), sharey=True)
    width = 0.18
    
    for axis, (mode, title) in zip(axes, modes):
        for offset, scheme, disp in zip((-1.5, -0.5, 0.5, 1.5), schemes, disp_schemes):
            ys = []
            for workload in workloads:
                subset = [
                    float(r["overhead_pct_v1"]) for r in rows
                    if r["access_mode"] == mode and r["scheme"] == scheme and r["workload"] == workload
                ]
                ys.append(sum(subset) / len(subset) if subset else 0.0)
            xs = np.arange(len(workloads)) + offset * width
            color = scheme_color(scheme)
            hatch = HATCHES.get(scheme, "")
            axis.bar(xs, ys, width=width, color=color, hatch=hatch, label=disp, edgecolor="#1F2937", lw=0.4, zorder=2)
            
        axis.set_xticks(range(len(workloads)))
        axis.set_xticklabels(workloads, fontsize=7)
        axis.set_title(title, fontsize=8.2)
        axis.set_axisbelow(True)
        axis.grid(True, axis="y")
        
    axes[0].set_ylabel("Sustained Overhead (%)", fontsize=8)
    axes[0].set_ylim(0, 3.1)
    
    handles, labels = axes[0].get_legend_handles_labels()
    fig.legend(handles, labels, frameon=False, ncol=4, loc="upper center", bbox_to_anchor=(0.55, 1.04), fontsize=7)
    
    fig.subplots_adjust(left=0.09, right=0.98, top=0.78, bottom=0.16, wspace=0.18)
    save_fig(fig, "fig5r_e4_sustained_overhead.pdf")

# ==========================================
# 8. fig5_e4_overhead_vs_hc.pdf
# ==========================================
def generate_fig5():
    csv_path = RESULTS_DIR / "E4_overhead_scaling.csv"
    rows = [r for r in _read_csv(csv_path) if r["status"] == "SUCCESS" and r["device"] == "HBM2" and r["kind"] == "hc_scan"]
    
    schemes = ["NONE", "PARA", "FIX", "ADA", "OURS"]
    disp_schemes = ["NONE", "PARA", "FIX", "ADA", "ReLoop*"]
    markers = ["o", "D", "s", "v", "*"]
    
    fix_rows = [float(row["overhead_pct"]) for row in rows if row["scheme"] == "FIX"]
    if fix_rows and max(fix_rows) <= 50.0:
        print("Warning: FIX max overhead <= 50% in E4_overhead_scaling.csv")
        
    fig, axis = plt.subplots(figsize=(3.48, 2.35))
    
    for scheme, disp, marker in zip(schemes, disp_schemes, markers):
        subset = sorted([row for row in rows if row["scheme"] == scheme], key=lambda x: int(x["hc"]))
        if not subset:
            continue
        xs = [int(row["hc"]) for row in subset]
        ys = [float(row["overhead_pct"]) for row in subset]
        axis.plot(xs, ys, label=disp, color=scheme_color(scheme), marker=marker, ms=3.5, lw=1.2, zorder=3)
        
    axis.axvline(1920, color="#0072B2", linestyle="--", lw=0.9, zorder=2)
    axis.axvline(1408, color="#D55E00", linestyle=":", lw=0.9, zorder=2)
    
    axis.text(4800, 46, "r1=10 boundary:\n1920 (g=1.5)\n1408 (g=1.1)", fontsize=5.8,
              bbox=dict(boxstyle="round,pad=0.2", facecolor="white", edgecolor="#CBD5E1", lw=0.5))
              
    axis.set_xlabel("HC first,min (HBM2)", fontsize=8)
    axis.set_ylabel("Cycle overhead vs NONE (%)", fontsize=8)
    axis.set_xlim(700, 15200)
    axis.set_ylim(-1.5, 62)
    
    axis.legend(frameon=False, ncol=2, fontsize=5.8, loc="upper right")
    axis.set_axisbelow(True)
    axis.grid(True, axis="y")
    
    fig.subplots_adjust(left=0.12, right=0.98, top=0.92, bottom=0.16)
    save_fig(fig, "fig5_e4_overhead_vs_hc.pdf")

if __name__ == "__main__":
    print("Starting generation of 8 clean figures with final fig1 adjustments...")
    generate_fig1()
    generate_fig2()
    generate_fig3r()
    generate_fig3s()
    generate_fig4r()
    generate_fig4_none()
    generate_fig5r()
    generate_fig5()
    print("All 8 figures successfully generated, finalized, and copied with exit code 0!")
