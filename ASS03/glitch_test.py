# ADC glitch test: does powering the Arduino from an external supply remove the glitch samples?
# records A0 raw (no glitch rejection) while nobody touches the keyboard, then compares every saved run
# run once per condition, changing only the power: python glitch_test.py usb, python glitch_test.py psu, then usb again
# without a label it only compares the saved runs

import sys
import time
import numpy as np
import matplotlib.pyplot as plt
from pyfirmata2 import Arduino
from filter_design import FS, BASE_DIR


DURATION = 120 # s per run: the quiet parts of the good_test recordings had 3 glitches in 41 s (USB), so ~9 expected
SPIKE = 20 # ADC steps: a glitch differs from both neighbours by more than this (quiet signal stays within 5 of rest)
RUNS = BASE_DIR / "data" / "glitch" # raw test runs, apart from the reference recordings


# glitches: single samples far from both neighbours (when nobody types, e.g. code 512 or above full scale)
def glitches(x):
    jump = np.abs(np.diff(x))
    return np.flatnonzero((jump[:-1] > SPIKE) & (jump[1:] > SPIKE)) + 1


# --- RECORD ---
if len(sys.argv) > 1:
    n = 1
    while (RUNS / f"{sys.argv[1]}{n}.tsv").exists():
        n += 1
    name = f"{sys.argv[1]}{n}"

    samples = [] # A0 as a fraction of AREF, nothing dropped or held
    board = Arduino(Arduino.AUTODETECT) # default baud rate, as in record.py
    board.analog[0].register_callback(samples.append)
    board.samplingOn(1) # 1 ms
    board.analog[0].enable_reporting()
    print(f"Recording {name} for {DURATION} s: don't touch the keyboard or the desk")
    time.sleep(DURATION)
    board.exit()

    RUNS.mkdir(parents=True, exist_ok=True)
    np.savetxt(RUNS / f"{name}.tsv", samples, fmt="%.4f",
               header="A0 as fraction of AREF, raw: glitches kept (glitch_test.py)")


# --- COMPARE THE SAVED RUNS ---
files = sorted(RUNS.glob("*.tsv"))
if not files:
    sys.exit("No runs yet: python glitch_test.py <power condition>, e.g. usb or psu")

fig, axes = plt.subplots(len(files), 1, sharex=True, sharey=True, figsize=(12, 8), constrained_layout=True, squeeze=False)
for ax, path in zip(axes[:, 0], files):
    x = np.loadtxt(path) * 1023 # ADC steps
    g = glitches(x)
    minutes = len(x) / FS / 60
    print(f"{path.stem}: {len(g)} glitches in {minutes:.1f} min ({len(g) / minutes:.1f} per min): "
          f"{np.sum(np.round(x[g]) == 512)} at code 512, {np.sum(x[g] > 1023)} above full scale, "
          f"rest level {np.median(x):.0f} steps")

    t = np.arange(len(x)) / FS
    ax.plot(t, x, linewidth=0.5)
    ax.plot(t[g], np.minimum(x[g], 1023), "rx", label="glitch") # above full scale drawn at 1023
    ax.set_title(f"{path.stem}: {len(g)} glitches ({len(g) / minutes:.1f} per min)")
    ax.legend(loc="upper right")

axes[-1, 0].set_xlabel("Time (s)")
axes[-1, 0].set_ylim(0, 1100)
fig.supylabel("A0 (ADC steps)")
plt.show()
