#!/usr/bin/env python3
"""Figures 1 and 2 of the paper: the phase model and the experimental setup.

    python analysis/figure_diagrams.py paper/figures
"""
from __future__ import annotations

import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.patches import FancyArrowPatch, FancyBboxPatch  # noqa: E402

INK = "#1f2933"
MUTED = "#5f6b7a"
LINE = "#9aa5b1"
BLUE = "#0072B2"
BLUE_BG = "#e6f1f8"
ORANGE = "#D55E00"
ORANGE_BG = "#fbeee6"
GREEN = "#2e7d32"
GREEN_BG = "#e8f3e9"
GREY_BG = "#f3f4f6"


def box(ax, x, y, w, h, title, lines=(), fc=GREY_BG, ec=LINE, title_color=INK, size=9, lw=1.0, r=0.012):
    ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle=f"round,pad=0.004,rounding_size={r}",
                                fc=fc, ec=ec, lw=lw))
    ax.text(x + w / 2, y + h - 0.022, title, ha="center", va="top", fontsize=size, color=title_color, weight="bold")
    for i, line in enumerate(lines):
        ax.text(x + w / 2, y + h - 0.062 - i * 0.036, line, ha="center", va="top", fontsize=size - 1.5, color=MUTED)


def arrow(ax, p, q, color=MUTED, style="-|>", lw=1.1, ls="-", rad=0.0, label=None, label_pos=0.5, label_dy=0.018):
    ax.add_patch(FancyArrowPatch(p, q, arrowstyle=style, mutation_scale=10, color=color, lw=lw, linestyle=ls,
                                 connectionstyle=f"arc3,rad={rad}", shrinkA=2, shrinkB=2))
    if label:
        x = p[0] + (q[0] - p[0]) * label_pos
        y = p[1] + (q[1] - p[1]) * label_pos + label_dy
        ax.text(x, y, label, ha="center", va="bottom", fontsize=7, color=color)


def canvas(w, h):
    fig = plt.figure(figsize=(w, h))
    ax = fig.add_axes([0, 0, 1, 1])
    ax.set_xlim(0, 1)
    ax.set_ylim(0, 1)
    ax.axis("off")
    return fig, ax


# ------------------------------------------------------------------ Figure 1
def figure1(out: Path) -> None:
    fig, ax = canvas(12, 5.6)
    phases = [
        ("Baseline", "baseline", ["customer_name"], "Starting schema", None),
        ("Expand", "expand", ["customer_name", "full_name (nullable)", "+ index CONCURRENTLY"],
         "Add new structure only", "rollback proven"),
        ("Migrate", "migrate", ["customer_name", "full_name (backfilled)"],
         "Batched backfill; gate halts\nif any full_name is NULL", None),
        ("Harden", "harden", ["customer_name (nullable)", "full_name + CHECK", "  NOT VALID, then VALIDATE"],
         "Enforce the new column", None),
        ("Contract", "contract", ["full_name"], "Drop the old column", "one-way"),
    ]
    x0, w, gap, y_top, h = 0.035, 0.168, 0.025, 0.93, 0.36
    xs = [x0 + i * (w + gap) for i in range(len(phases))]
    for i, (name, lab, cols, what, note) in enumerate(phases):
        x = xs[i]
        contract = lab == "contract"
        fc, ec, tc = (ORANGE_BG, ORANGE, ORANGE) if contract else (BLUE_BG, BLUE, BLUE)
        ax.add_patch(FancyBboxPatch((x, y_top - h), w, h, boxstyle="round,pad=0.004,rounding_size=0.012",
                                    fc=fc, ec=ec, lw=1.2))
        ax.text(x + w / 2, y_top - 0.02, name, ha="center", va="top", fontsize=11, weight="bold", color=tc)
        ax.text(x + w / 2, y_top - 0.062, f"label: {lab}", ha="center", va="top", fontsize=7.5, color=MUTED, family="monospace")
        ax.text(x + w / 2, y_top - 0.105, what, ha="center", va="top", fontsize=8, color=INK, linespacing=1.3)
        # schema mini-table
        ty = y_top - 0.19
        ax.text(x + 0.012, ty, "customer", fontsize=7.5, color=MUTED, weight="bold", va="top")
        for j, c in enumerate(cols):
            ax.text(x + 0.012, ty - 0.034 - j * 0.03, c, fontsize=7.5, color=INK, va="top", family="monospace")
        if i < len(phases) - 1:
            arrow(ax, (x + w, y_top - h / 2), (xs[i + 1], y_top - h / 2), color=INK, lw=1.3)
    # approval gate before contract
    gx = xs[4] - gap / 2
    ax.text(gx, y_top - h - 0.035, "manual\napproval", ha="center", va="top", fontsize=7.5, color=ORANGE, weight="bold")
    ax.plot([gx, gx], [y_top - h - 0.03, y_top + 0.01], color=ORANGE, lw=1.2, ls=(0, (3, 2)))

    # application versions lane
    lane_y = 0.40
    ax.text(0.035, lane_y + 0.075, "Application version serving traffic (rolled between phases)", fontsize=9,
            color=INK, weight="bold", va="bottom")
    versions = [
        ("v1  OLD_ONLY", xs[0], xs[1] + w * 0.55, "#c9d6e2"),
        ("v2  DUAL_WRITE_READ_OLD", xs[1] + w * 0.55, xs[3] + w * 0.35, "#a9c6dc"),
        ("v3  DUAL_WRITE_READ_NEW", xs[3] + w * 0.35, xs[3] + w * 0.75, "#7fb0d3"),
        ("v4  NEW_ONLY", xs[3] + w * 0.75, xs[4] + w, "#4f93c4"),
    ]
    for k, (name, a, b, col) in enumerate(versions):
        yy = lane_y - k * 0.052
        ax.add_patch(FancyBboxPatch((a, yy), b - a, 0.04, boxstyle="round,pad=0.002,rounding_size=0.008", fc=col, ec="none"))
        if b - a < 0.12:   # short bar: label to its left
            ax.text(a - 0.008, yy + 0.02, name, fontsize=7.5, va="center", ha="right", color=INK, family="monospace")
        else:
            ax.text(a + 0.008, yy + 0.02, name, fontsize=7.5, va="center", color=INK, family="monospace")
    ax.text(0.035, lane_y - 4 * 0.052 + 0.005,
            "v2 writes both columns and shadow-reads the new one; v3 reads the new one; v4 uses only the new one.",
            fontsize=7.5, color=MUTED, va="top")

    # reversibility bracket
    by = 0.105
    ax.annotate("", xy=(xs[0], by), xytext=(xs[3] + w, by),
                arrowprops=dict(arrowstyle="|-|", color=GREEN, lw=1.2, mutation_scale=4))
    ax.text((xs[0] + xs[3] + w) / 2, by - 0.018, "Reversible: each phase has a rollback, and the old version still works",
            ha="center", va="top", fontsize=8, color=GREEN)
    ax.annotate("", xy=(xs[4], by), xytext=(xs[4] + w, by),
                arrowprops=dict(arrowstyle="|-|", color=ORANGE, lw=1.2, mutation_scale=4))
    ax.text(xs[4] + w / 2, by - 0.018, "Irreversible", ha="center", va="top", fontsize=8, color=ORANGE)
    ax.text(0.5, 0.018, "Every DDL changeset starts with SET lock_timeout; the pipeline retries with back-off when it fires.",
            ha="center", fontsize=8, color=MUTED)
    fig.savefig(out, dpi=200)
    plt.close(fig)


# ------------------------------------------------------------------ Figure 2
def figure2(out: Path) -> None:
    fig, ax = canvas(12, 6.2)
    # GitHub
    box(ax, 0.02, 0.62, 0.15, 0.25, "GitHub repository",
        ["changelogs (phase labels)", "pipelines, scripts", "app source"], fc="#ffffff")
    box(ax, 0.02, 0.22, 0.15, 0.22, "GitHub Actions",
        ["phase linter", "compatibility tests", "phases on RDS (own DB)"], fc="#ffffff")
    arrow(ax, (0.095, 0.62), (0.095, 0.44))
    ax.text(0.105, 0.53, "on push", fontsize=7, color=MUTED, va="center")

    # Jenkins host
    ax.add_patch(FancyBboxPatch((0.21, 0.06), 0.53, 0.88, boxstyle="round,pad=0.004,rounding_size=0.015",
                                fc="#fafbfc", ec=LINE, lw=1.2, ls=(0, (4, 2))))
    ax.text(0.225, 0.925, "Jenkins host (EC2 m6i.large)", fontsize=9.5, color=MUTED, weight="bold", va="top")

    box(ax, 0.235, 0.66, 0.2, 0.22, "Campaign driver",
        ["randomised plan (seed)", "one run at a time", "collects runs.csv"], fc=GREEN_BG, ec=GREEN, title_color=GREEN)
    box(ax, 0.505, 0.66, 0.215, 0.22, "Run pipeline (per run)",
        ["lint, then phase by phase:", "deploy-phase.sh, retry", "on lock timeout"], fc=BLUE_BG, ec=BLUE, title_color=BLUE)
    arrow(ax, (0.435, 0.77), (0.505, 0.77), label="parameters", label_dy=0.008)
    arrow(ax, (0.17, 0.745), (0.235, 0.745), label="checkout", label_dy=0.008)

    box(ax, 0.505, 0.43, 0.215, 0.17, "Liquibase 4.29 (Docker)", ["update --label-filter=<phase>"], fc="#ffffff")
    arrow(ax, (0.6125, 0.66), (0.6125, 0.60))

    box(ax, 0.235, 0.43, 0.2, 0.17, "k6 load", ["20 or 100 req/s, 2 s timeout", "60% read, 40% write"], fc="#ffffff")
    box(ax, 0.235, 0.22, 0.2, 0.15, "nginx", ["drains an instance", "before each restart"], fc="#ffffff")
    box(ax, 0.235, 0.075, 0.095, 0.11, "app-a", ["v1 to v4"], fc="#ffffff", size=8.5)
    box(ax, 0.34, 0.075, 0.095, 0.11, "app-b", ["v1 to v4"], fc="#ffffff", size=8.5)
    arrow(ax, (0.30, 0.22), (0.2825, 0.185))
    arrow(ax, (0.37, 0.22), (0.3875, 0.185))

    box(ax, 0.505, 0.235, 0.215, 0.135, "Lock sampler", ["pg_blocking_pids every 100 ms"], fc=ORANGE_BG, ec=ORANGE, title_color=ORANGE)
    box(ax, 0.505, 0.075, 0.215, 0.115, "Long reader", ["holds a lock after the DDL queues"], fc=ORANGE_BG, ec=ORANGE, title_color=ORANGE)

    # RDS: tall, so every connection reaches it horizontally
    box(ax, 0.80, 0.10, 0.18, 0.60, "Amazon RDS",
        ["PostgreSQL 16", "db.m6g.large", "", "fresh database", "per run"], fc="#ffffff", ec=INK)
    arrow(ax, (0.72, 0.515), (0.80, 0.515), label="DDL", label_dy=0.008)
    arrow(ax, (0.72, 0.30), (0.80, 0.30), style="<|-", label="samples", label_dy=0.008)
    arrow(ax, (0.72, 0.13), (0.80, 0.13), label="holds lock", label_dy=0.008)
    # app queries: around the measurement boxes, below them
    ax.plot([0.3875, 0.3875, 0.89], [0.075, 0.035, 0.035], color=MUTED, lw=1.1)
    arrow(ax, (0.89, 0.035), (0.89, 0.10))
    ax.text(0.62, 0.018, "application queries", ha="center", va="top", fontsize=7, color=MUTED)
    arrow(ax, (0.335, 0.43), (0.335, 0.37))
    ax.text(0.343, 0.40, "requests", fontsize=7, color=MUTED, va="center")

    # results, above RDS
    ax.text(0.985, 0.90, "Per run: phases.csv, locks.csv,\nk6.csv -> summary.csv: failed\n"
            "requests, blocked-session-seconds,\nlock waits, p95/p99 per phase",
            ha="right", va="top", fontsize=7.5, color=MUTED, linespacing=1.35)
    fig.savefig(out, dpi=200)
    plt.close(fig)


if __name__ == "__main__":
    out = Path(sys.argv[1] if len(sys.argv) > 1 else "paper/figures")
    out.mkdir(parents=True, exist_ok=True)
    figure1(out / "fig1_phase_model.png")
    figure2(out / "fig2_architecture.png")
    print("wrote", out / "fig1_phase_model.png", out / "fig2_architecture.png")
