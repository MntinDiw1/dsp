# main program: unit tests, our IIR filters and a replay of the speed-ramp recording (raw vs filtered)
# python3 main.py -scope: then the real-time monitor, which needs the board with cpp/StandardFirmata

import test_iir # unit tests run first: a failing test stops the program here
import sys
import numpy as np
import matplotlib.pyplot as plt
from iir_filter import IIRfilter
from filter_design import LOW, HIGH, SOS, ENV_FC, ENV_SOS, RATE_FC, RATE_SOS, load
from typing_speed import TypingSpeed, WPM_SCALE, plot_run


RECORDING = "ramp_test"


# --- FILTERS ---
# designed in filter_design.py; TypingSpeed chains them: band-pass -> |.| -> leaky integrator -> threshold -> rate low-pass
print(f"Band-pass {LOW}-{HIGH} Hz, 4 sections [b0, b1, b2, a0, a1, a2]:\n{SOS}")
print(f"Leaky integrator (envelope) {ENV_FC:g} Hz: {ENV_SOS}")
print(f"Rate low-pass {RATE_FC:g} Hz: {RATE_SOS}")


# --- REPLAY THE RECORDING ---
# one sample at a time through the same code as the real-time monitor
x, fs, keys = load(RECORDING)
monitor = TypingSpeed()
out = np.array([(v, *monitor.process(v), monitor.wpm) for v in x.tolist()]) # raw, band-pass, envelope, click, WPM

# typed speed: the logged key presses through the same rate low-pass as the detected clicks
key_log = np.zeros(len(x))
key_log[keys[keys < len(x)]] = 1
rate = IIRfilter(RATE_SOS)
typed = np.array([rate.dofilter(k) for k in key_log]) * WPM_SCALE

print(f"{RECORDING}: {len(keys)} keys logged, {np.sum(out[:, 3]):.1f} keystrokes detected")
plot_run(out, RECORDING, typed)
plt.show() # with -scope, the real-time monitor starts when this window is closed


# --- REAL-TIME MONITOR ---
if "-scope" in sys.argv[1:]:
    import typing_monitor # live scope, typing speed and callback timing; stops with a message if no Arduino is found
