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

REPORT_DIR = Path(__file__).resolve().parent
CODE_DIR = REPORT_DIR.parent  # folder holding the submitted scripts and data/
sys.path.insert(0, str(CODE_DIR))  # lets the submitted scripts import each other

from saveSVGPDF import save_fig
plt.show = lambda *args, **kwargs: None  # the scripts call plt.show(): skip opening windows


# run a script so its own save_fig() calls export PDF and SVG to Report/figs/
def export(script):
    runpy.run_path(str(CODE_DIR / script), run_name="__main__")
    plt.close("all")


for script in ("filter_design.py", "test_iir.py", "benchmark.py", "typing_speed.py"):
    export(script)

from typing_speed import plot_run
for path in sorted((CODE_DIR / "data" / "monitor").glob("monitor*.tsv")):
    out = np.atleast_2d(np.loadtxt(path))
    if out.shape[1] == 6:
        plot_run(out, path.stem)
        save_fig(plt.gcf(), f"t4_{path.stem}")
        plt.close("all")
    else:
        print(f"Skipping {path.name} ({out.shape[1]} columns; expected 6)")
