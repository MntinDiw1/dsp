# report figures (not part of the submission): runs the submitted scripts and saves their figures
# at the report width as PDF and SVG in Report/figs/, so the figures always match the code
# live runs in data/monitor/ are plotted with typing_speed.plot_run, as in typing_monitor.py

from pathlib import Path
import runpy
import sys

import numpy as np
import matplotlib
matplotlib.use("Agg")  # save to file only, no plot windows
import matplotlib.pyplot as plt
from matplotlib.layout_engine import ConstrainedLayoutEngine

REPORT_DIR = Path(__file__).resolve().parent
CODE_DIR = REPORT_DIR.parent  # folder holding the submitted scripts and data/
FIGS_DIR = REPORT_DIR / "figs"
sys.path.insert(0, str(CODE_DIR))  # lets the submitted scripts import each other
WIDTH = 7  # inches, figure width in the report (height keeps each figure's aspect ratio)

# One style for every figure (set before the scripts create their figures)
plt.rcParams.update({
    "font.size": 9, "axes.titlesize": 9, "legend.fontsize": 8,
    "axes.grid": True, "grid.alpha": 0.4,
})
plt.show = lambda *args, **kwargs: None  # the scripts call plt.show(): keep their figures open instead


# resize a figure to the report width and save it as PDF and SVG
def save(fig, name):
    w, h = fig.get_size_inches()
    fig.set_size_inches(WIDTH, WIDTH * h / w)
    if not isinstance(fig.get_layout_engine(), ConstrainedLayoutEngine):
        fig.tight_layout()
    for extension in ("pdf", "svg"):
        fig.savefig(FIGS_DIR / f"{name}.{extension}")
    print(f"saved figs/{name}.pdf and .svg")


# run a submitted script and save its figures, in the order it creates them, under the given names
def export(script, names):
    runpy.run_path(str(CODE_DIR / script), run_name="__main__")
    numbers = plt.get_fignums()
    assert len(numbers) == len(names), f"{script} drew {len(numbers)} figures: update the names here"
    for number, name in zip(numbers, names):
        save(plt.figure(number), name)
    plt.close("all")


FIGS_DIR.mkdir(exist_ok=True)
export("filter_design.py", ["t1_recordings", "t1_spectra"])
export("test_iir.py", ["t2_tests"])
export("benchmark.py", ["t2_benchmark"])
export("typing_speed.py", ["t4_detection", "t4_wpm"])

from typing_speed import plot_run
for path in sorted((CODE_DIR / "data" / "monitor").glob("monitor*.tsv")):
    plot_run(np.loadtxt(path).reshape(-1, 4), path.stem)
    save(plt.gcf(), f"t4_{path.stem}")
    plt.close("all")
