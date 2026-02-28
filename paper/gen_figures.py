"""
Generate paper figures for the DB Internals paper.
Outputs PDF figures to paper/figures/.
Run: conda run -n db-internals python paper/gen_figures.py
"""

import os
import pandas as pd
import numpy as np
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import matplotlib.patches as mpatches
from matplotlib.lines import Line2D

# ── output directory ──────────────────────────────────────────────
OUT = os.path.join(os.path.dirname(__file__), "figures")
os.makedirs(OUT, exist_ok=True)

RESULTS = os.path.join(os.path.dirname(__file__), "..", "results")
TIMEOUT = 300.0

# ── shared style ─────────────────────────────────────────────────
plt.rcParams.update({
    "font.family":      "serif",
    "font.size":        9,
    "axes.titlesize":   10,
    "axes.labelsize":   9,
    "legend.fontsize":  8,
    "xtick.labelsize":  8,
    "ytick.labelsize":  8,
    "figure.dpi":       150,
    "pdf.fonttype":     42,   # embed fonts for Overleaf
})

C_PG   = "#1565C0"   # blue
C_S2   = "#E65100"   # orange
C_WIN  = "#2E7D32"   # green
C_LOSE = "#B71C1C"   # red
C_TIM  = "#7B1FA2"   # purple  (timeout marker)
C_CTE  = "#9E9E9E"   # grey    (CTE query)

# ─────────────────────────────────────────────────────────────────
# Figure 1  TPC-DS per-query speedup scatter
# ─────────────────────────────────────────────────────────────────
def fig_tpcds_scatter():
    ni = pd.read_csv(os.path.join(RESULTS, "tpcds_results_nonindexed.csv"))
    ix = pd.read_csv(os.path.join(RESULTS, "tpcds_results_indexed.csv"))

    fig, axes = plt.subplots(1, 2, figsize=(6.8, 3.0), sharey=False)

    for ax, df, title in [
        (axes[0], ni, "(a) Non-indexed"),
        (axes[1], ix, "(b) Indexed"),
    ]:
        qs = df["query"].astype(int)
        for _, row in df.iterrows():
            q = int(row["query"])
            cte = str(row.get("cte_query", "False")).lower() == "true"
            pg_ok  = pd.notna(row["pg_native_s"])
            s2_ok  = pd.notna(row["simpli2_s"])

            # skip fully missing rows (both timed out / skipped)
            if not pg_ok and not s2_ok:
                continue

            if cte:
                ax.scatter(q, 1.0, c=C_CTE, s=14, marker="s",
                           zorder=2, alpha=0.7)
                continue

            if s2_ok and pg_ok:
                speedup = row["simpli2_s"] / row["pg_native_s"] \
                          if row["pg_native_s"] > 0 else 1.0
                # plot as PG/S2 ratio: > 1 means S2 faster
                ratio = row["pg_native_s"] / row["simpli2_s"]
                color = C_WIN if ratio >= 1.0 else C_LOSE
                ax.scatter(q, ratio, c=color, s=18, zorder=3, alpha=0.85)
            elif not s2_ok and pg_ok:
                # S2 timeout
                ax.scatter(q, 0.0, c=C_TIM, s=40, marker="v",
                           zorder=4, alpha=0.9)
            elif not pg_ok and s2_ok:
                # PG timeout (rare)
                ax.scatter(q, 999, c=C_PG, s=40, marker="^",
                           zorder=4, alpha=0.9)

        ax.axhline(1.0, color="black", lw=0.8, ls="--", zorder=1)
        ax.set_title(title)
        ax.set_xlabel("TPC-DS Query Number")
        ax.set_yscale("log")
        ax.set_ylim(0.003, 60)
        ax.set_xlim(0, 100)
        ax.set_ylabel("PG time / S² time  (log scale)")
        ax.yaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(
            lambda y, _: f"{y:.0f}×" if y >= 1 else f"{y:.2f}×"))

        # annotate extreme outlier Q72
        if 72 in df["query"].astype(int).values:
            row72 = df[df["query"].astype(int) == 72].iloc[0]
            if pd.notna(row72["pg_native_s"]) and pd.notna(row72["simpli2_s"]):
                ratio72 = row72["pg_native_s"] / row72["simpli2_s"]
                ax.annotate("Q72\n(184×\nslower)",
                            xy=(72, ratio72), xytext=(60, ratio72 * 0.35),
                            fontsize=7, color=C_LOSE,
                            arrowprops=dict(arrowstyle="->", color=C_LOSE, lw=0.8))

    # legend
    legend_elements = [
        Line2D([0], [0], marker="o", color="w", markerfacecolor=C_WIN,  markersize=6, label="S² wins"),
        Line2D([0], [0], marker="o", color="w", markerfacecolor=C_LOSE, markersize=6, label="S² loses"),
        Line2D([0], [0], marker="v", color="w", markerfacecolor=C_TIM,  markersize=7, label="S² timeout"),
        Line2D([0], [0], marker="s", color="w", markerfacecolor=C_CTE,  markersize=6, label="CTE query"),
        Line2D([0], [0], color="black", lw=0.8, ls="--", label="Break-even (1×)"),
    ]
    axes[1].legend(handles=legend_elements, loc="upper left",
                   framealpha=0.9, edgecolor="grey")

    fig.tight_layout(pad=0.8)
    path = os.path.join(OUT, "tpcds_scatter.pdf")
    fig.savefig(path, bbox_inches="tight")
    plt.close(fig)
    print(f"Saved: {path}")


# ─────────────────────────────────────────────────────────────────
# Figure 2  JOB n_fkfk grouped bar chart
# ─────────────────────────────────────────────────────────────────
def fig_job_fkfk_bar():
    ni_speedup = [0.939, 0.943, 0.875, 2.368, 1.064]
    ix_speedup = [0.807, 1.385, 0.407, 1.256, 0.532]
    labels     = ["0\n(n=2)", "1\n(n=26)", "2\n(n=8)", "3\n(n=26)", "4\n(n=11)"]
    x = np.arange(len(labels))
    w = 0.35

    fig, ax = plt.subplots(figsize=(4.5, 2.8))
    bars_ni = ax.bar(x - w/2, ni_speedup, w, label="Non-indexed",
                     color=C_PG, alpha=0.85, edgecolor="white")
    bars_ix = ax.bar(x + w/2, ix_speedup, w, label="Indexed",
                     color=C_S2, alpha=0.85, edgecolor="white")

    ax.axhline(1.0, color="black", lw=0.9, ls="--")
    ax.set_xlabel("$n_{\\mathrm{fkfk}}$ (FK→FK join count)")
    ax.set_ylabel("Avg S² speedup vs PG")
    ax.set_xticks(x)
    ax.set_xticklabels(labels)
    ax.set_ylim(0, 3.0)
    ax.set_title("JOB: Average Simpli² Speedup by FK–FK Join Count")
    ax.legend(framealpha=0.9, edgecolor="grey")

    # annotate sweet spot
    ax.annotate("Sweet spot\n(2.37×)", xy=(3 - w/2, 2.368),
                xytext=(3 - w/2 - 0.8, 2.6),
                fontsize=7.5, color=C_PG,
                arrowprops=dict(arrowstyle="->", color=C_PG, lw=0.8))

    fig.tight_layout(pad=0.6)
    path = os.path.join(OUT, "job_fkfk_bar.pdf")
    fig.savefig(path, bbox_inches="tight")
    plt.close(fig)
    print(f"Saved: {path}")


# ─────────────────────────────────────────────────────────────────
# Figure 3  C3 overall bar comparison (4 scenarios)
# ─────────────────────────────────────────────────────────────────
def fig_c3_overall():
    scenarios = ["JOB\nNon-indexed", "JOB\nIndexed",
                 "TPC-DS\nNon-indexed", "TPC-DS\nIndexed"]
    pg  = [589.66,  140.73,  6738.21, 6713.12]
    s2  = [212.85,  4166.38, 10084.21, 10049.22]
    c3  = [212.85,  145.72,  6745.25,  6712.46]

    x = np.arange(len(scenarios))
    w = 0.26

    fig, ax = plt.subplots(figsize=(5.5, 3.2))
    ax.bar(x - w,   pg, w, label="Pure PG",    color=C_PG, alpha=0.85, edgecolor="white")
    ax.bar(x,       s2, w, label="Pure S²",    color=C_S2, alpha=0.85, edgecolor="white")
    ax.bar(x + w,   c3, w, label="C3 Hybrid",  color=C_WIN, alpha=0.9, edgecolor="white")

    ax.set_yscale("log")
    ax.set_ylabel("Total time (s, penalty-adjusted, log scale)")
    ax.set_xticks(x)
    ax.set_xticklabels(scenarios)
    ax.set_title("C3 Adaptive Policy vs Pure PG and Pure Simpli²")
    ax.legend(framealpha=0.9, edgecolor="grey")
    ax.yaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(
        lambda y, _: f"{y:,.0f}s"))

    # label JOB indexed bars where the gap is most dramatic
    for xi, (p, s, c) in enumerate(zip(pg, s2, c3)):
        if xi == 1:  # JOB indexed
            ax.text(xi - w,   p * 1.08, f"{p:.0f}",  ha="center", fontsize=6.5, color=C_PG)
            ax.text(xi,       s * 1.08, f"{s:,.0f}", ha="center", fontsize=6.5, color=C_S2)
            ax.text(xi + w,   c * 1.08, f"{c:.0f}",  ha="center", fontsize=6.5, color=C_WIN)

    fig.tight_layout(pad=0.6)
    path = os.path.join(OUT, "c3_overall.pdf")
    fig.savefig(path, bbox_inches="tight")
    plt.close(fig)
    print(f"Saved: {path}")


# ─────────────────────────────────────────────────────────────────
# Figure 4  TPC-DS timeout breakdown: n_fkfk=0 vs ≥1
# ─────────────────────────────────────────────────────────────────
def fig_tpcds_fkfk_bar():
    categories = ["$n_{\\mathrm{fkfk}}=0$\n(n=50)", "$n_{\\mathrm{fkfk}}\\geq 1$\n(n=4)"]
    ni_speedup = [0.972, 1.811]
    ix_speedup = [1.052, 1.149]
    ni_to      = [11, 0]
    ix_to      = [11, 0]

    x = np.arange(len(categories))
    w = 0.32

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(5.5, 2.8))

    # left: speedup
    ax1.bar(x - w/2, ni_speedup, w, label="Non-indexed",
            color=C_PG, alpha=0.85, edgecolor="white")
    ax1.bar(x + w/2, ix_speedup, w, label="Indexed",
            color="#FF8F00", alpha=0.85, edgecolor="white")
    ax1.axhline(1.0, color="black", lw=0.9, ls="--")
    ax1.set_ylim(0, 2.3)
    ax1.set_ylabel("Avg S² speedup vs PG")
    ax1.set_xticks(x); ax1.set_xticklabels(categories)
    ax1.set_title("Avg Speedup")
    ax1.legend(framealpha=0.9, fontsize=7.5, edgecolor="grey")

    # right: timeout count
    ax2.bar(x - w/2, ni_to, w, label="Non-indexed",
            color=C_TIM, alpha=0.8, edgecolor="white")
    ax2.bar(x + w/2, ix_to, w, label="Indexed",
            color="#CE93D8", alpha=0.8, edgecolor="white")
    ax2.set_ylim(0, 14)
    ax2.set_ylabel("S² timeout count")
    ax2.set_xticks(x); ax2.set_xticklabels(categories)
    ax2.set_title("Timeout Count")
    ax2.legend(framealpha=0.9, fontsize=7.5, edgecolor="grey")

    fig.suptitle("TPC-DS (non-CTE): FK–FK Count vs Simpli² Outcome",
                 fontsize=9.5, y=1.01)
    fig.tight_layout(pad=0.7)
    path = os.path.join(OUT, "tpcds_fkfk_bar.pdf")
    fig.savefig(path, bbox_inches="tight")
    plt.close(fig)
    print(f"Saved: {path}")


# ─────────────────────────────────────────────────────────────────
if __name__ == "__main__":
    fig_tpcds_scatter()
    fig_job_fkfk_bar()
    fig_c3_overall()
    fig_tpcds_fkfk_bar()
    print("\nAll figures written to paper/figures/")
