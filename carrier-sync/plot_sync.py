"""Headless diagnostic plots for the BPSK simulation."""

import numpy as np
from matplotlib.figure import Figure


def plot(cfg, burst, results, metrics, path):
    ink, muted, grid = "#17283D", "#52647A", "#DCE4EB"
    colors = {"Received": "#72829A", "Square-law": "#007E78", "Costas loop": "#C25115"}
    fig = Figure(figsize=(12, 9.5), facecolor="white")
    layout = fig.add_gridspec(
        3,
        3,
        height_ratios=(1.48, 0.82, 0.82),
        left=0.085,
        right=0.965,
        top=0.825,
        bottom=0.075,
        wspace=0.27,
        hspace=0.52,
    )
    fig.text(0.06, 0.947, "BPSK carrier synchronization", fontsize=21, weight="bold", color=ink)
    fig.text(
        0.06,
        0.911,
        f"{cfg.bits:,} payload bits    /    {cfg.rate:g} baud    /    "
        f"Eb/N₀ = {cfg.ebn0_db:g} dB    /    {cfg.phase_deg:g}° initial phase    /    "
        f"{cfg.offset_hz:g} Hz offset    /    {cfg.step_hz:+g} Hz step",
        color=muted,
        fontsize=11,
    )

    def style(ax):
        ax.set_axisbelow(True)
        ax.grid(color=grid, linewidth=0.7)
        ax.spines[:].set_visible(False)
        ax.tick_params(colors=muted, labelsize=9, length=0, pad=5)

    clouds = {"Received": burst.samples.mean(axis=1), **{k: v.symbols for k, v in results.items()}}
    limit = max(2, np.ceil(np.percentile(np.abs(clouds["Received"][cfg.preamble :]), 99.9) * 2) / 2)
    for i, (name, symbols) in enumerate(clouds.items()):
        ax = fig.add_subplot(layout[0, i])
        style(ax)
        ax.set_aspect("equal")
        ax.set(xlim=(-limit, limit), ylim=(-limit, limit))
        ax.axhline(0, color=grid)
        ax.axvline(0, color=grid)
        ax.set_xlabel("In-phase", color=muted)
        if i == 0:
            ax.set_ylabel("Quadrature", color=muted)
        payload = symbols[cfg.preamble :]
        points = payload[np.linspace(0, len(payload) - 1, min(4000, len(payload)), dtype=int)]
        ax.scatter(points.real, points.imag, color=colors[name], s=5, alpha=0.29, linewidths=0)
        ax.scatter([-1, 1], [0, 0], marker="+", color=ink, s=100, linewidths=1.6)
        ax.set_title(name, loc="left", pad=25, color=colors[name], weight="bold", fontsize=13)
        subtitle = "Before correction"
        if name in metrics:
            m = metrics[name]
            subtitle = f"{m['phase_rmse_deg']:.2f}° phase RMS   ·   Bit errors: {m['bit_errors']:,}"
        ax.text(0, 1.04, subtitle, transform=ax.transAxes, fontsize=10, color=muted)

    freq = fig.add_subplot(layout[1, :])
    phase = fig.add_subplot(layout[2, :], sharex=freq)
    for ax, title, unit in [
        (freq, "Carrier offset", "Hz"),
        (phase, "Phase error modulo 180°", "Degrees"),
    ]:
        style(ax)
        ax.set_title(title, loc="left", color=ink, weight="bold", fontsize=13, pad=12)
        ax.set_ylabel(unit, color=muted)
        ax.axvspan(0, cfg.preamble / cfg.rate, color="#EEF2F7")
        ax.set_xlim(0, (cfg.bits + cfg.preamble) / cfg.rate)
    phase.set_xlabel("Time (s)   ·   Shaded region: preamble", color=muted, labelpad=9)
    for name, result in results.items():
        freq.plot(burst.time, result.hz, color=colors[name], lw=1.5, label=name)
        phase.plot(
            burst.time,
            result.phase_error_deg(burst),
            color=colors[name],
            lw=0.85,
            zorder=3 if name == "Square-law" else 2,
        )
    freq.plot(burst.time, burst.hz, color=ink, lw=1.2, ls="--", label="True offset")
    freq.legend(
        loc="lower right",
        bbox_to_anchor=(1, 1.015),
        ncols=3,
        frameon=False,
        fontsize=10,
        labelcolor=muted,
    )
    fig.savefig(path, dpi=150)
