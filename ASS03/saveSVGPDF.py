# DO NOT SUBMIT: report-only helper — strip all saveSVGPDF imports/calls and exclude this file before zipping!
# (Mutates plt.rcParams, resizes interactive windows, writes Report/figs/, and ConstrainedLayoutEngine needs Matplotlib >= 3.6)
# Saves matplotlib figures to Report/figs/ as vector PDF and SVG at a consistent report width

from pathlib import Path
import matplotlib.pyplot as plt
from matplotlib.layout_engine import ConstrainedLayoutEngine


FIGS_DIR = Path(__file__).resolve().parent / "Report" / "figs"
WIDTH = 7 # inches, matches the report text width

plt.rcParams.update({
    "font.size": 9, "axes.titlesize": 9, "legend.fontsize": 8,
    "axes.grid": True, "grid.alpha": 0.35,
})


def save_fig(fig, name, width=WIDTH):
    FIGS_DIR.mkdir(parents=True, exist_ok=True)
    w, h = fig.get_size_inches()
    fig.set_size_inches(width, width * h / w)
    if not isinstance(fig.get_layout_engine(), ConstrainedLayoutEngine):
        fig.tight_layout()
    for ext in ("pdf", "svg"):
        fig.savefig(FIGS_DIR / f"{name}.{ext}")
    print(f"Saved Report/figs/{name}.pdf and .svg")
