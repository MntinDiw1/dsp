# Cost of the envelope (leaky integrator) detector against the hold-off detector, for the critical analysis
# run from ASS03: PYTHONPATH=. python leaky_detector/leaky_cost.py

import time
import importlib.util
import numpy as np
from iir_filter import IIRfilter
from filter_design import FS, SOS, RECORDINGS, load
from typing_speed import TypingSpeed as Leaky, ENV_FC, TRIGGER, REARM, lowpass

spec = importlib.util.spec_from_file_location("old", "typing_speed.py") # the hold-off detector in ASS03
old = importlib.util.module_from_spec(spec)
spec.loader.exec_module(old)

BEST_FC = 88.3 # optimise.py's best cut-off (TRIGGER and REARM were found with it)
START = int(0.1 * FS)


# click sample indices of one detector over one recording
def run(monitor, x):
    return np.array([i for i, v in enumerate(x) if monitor.process(v)[-1]])


# best time per sample of process() over a recording (fresh detector each repeat, the fastest repeat has least jitter)
def time_it(make, x, repeats=7):
    best = np.inf
    for r in range(repeats):
        monitor = make()
        t0 = time.perf_counter()
        for v in x:
            monitor.process(v)
        best = min(best, (time.perf_counter() - t0) / len(x))
    return best


# --- ARITHMETIC AND DELAY (theory) ---
print("per sample: hold-off 5 sections (4 band-pass + rate) = 25 multiplies, 20 adds, 1 compare")
print("            envelope 6 sections = 30 multiplies, 24 adds, 2 compares (+20 %); "
      "3 of the envelope's 5 multiplies are by b1 = b2 = a2 = 0")
for fc in (BEST_FC, ENV_FC):
    a = np.exp(-2 * np.pi * fc / FS) # pole of the matched-z 1st order low-pass
    gain = lambda f: (1 - a) / abs(1 - a * np.exp(-2j * np.pi * f / FS))
    print(f"envelope {fc:.1f} Hz: pole {a:.3f}, time constant {1000 / (2 * np.pi * fc):.1f} ms, "
          f"group delay at DC a/(1-a) = {a / (1 - a):.2f} samples = {1000 * a / (1 - a) / FS:.2f} ms, "
          f"gain at 204 Hz {20 * np.log10(gain(204)):.1f} dB (lowest ripple of |band-pass|: 2 x 102 Hz)")
A = np.exp(-2 * np.pi * old.RATE_FC / FS)
print(f"rate low-pass {old.RATE_FC} Hz: group delay at DC {A / (1 - A) / FS:.2f} s (both detectors)")


# --- REPLAY (measured) ---
print("\nrecording: keystrokes detected (logged), quiet false clicks, median click delay against the hold-off detector, "
      "median envelope/|y| peak")
for speed in RECORDINGS:
    x, fs, keys = load(speed)
    typing = (max(START, keys[0] - int(0.5 * fs)), keys[-1] + int(0.5 * fs))
    bandpass = IIRfilter(SOS)
    y = np.array([bandpass.dofilter(v) for v in x])

    ref = run(old.TypingSpeed(), x)
    row = [f"hold-off {len(ref) / 2:.1f} ({len(keys)}), {np.sum((ref < typing[0]) | (ref > typing[1]))} false"]

    for fc in (BEST_FC, ENV_FC):
        clicks = run(Leaky(fc, TRIGGER, REARM), x)
        envelope = IIRfilter(lowpass(fc))
        env = np.array([envelope.dofilter(abs(v)) for v in y])

        near = [c - ref[np.argmin(np.abs(ref - c))] for c in clicks if np.min(np.abs(ref - c)) < 0.03 * fs]
        peaks = [env[c:c + 30].max() / np.abs(y[c:c + 30]).max() for c in ref] # 30 ms after each hold-off click
        row.append(f"envelope {fc:.1f} Hz {len(clicks) / 2:.1f}, "
                   f"{np.sum((clicks < typing[0]) | (clicks > typing[1]))} false, "
                   f"delay {1000 * np.median(near) / fs:+.1f} ms ({len(near)} of {len(clicks)} matched), "
                   f"peak ratio {np.median(peaks):.2f}")
    print(f"{speed}:\n  " + "\n  ".join(row))



# --- RUN TIME (measured, this laptop) ---
x = load("ultra")[0]
t_old = time_it(old.TypingSpeed, x)
t_env = time_it(Leaky, x)
print(f"\nprocess() per sample, best of 7 over the ultra recording: hold-off {1e6 * t_old:.2f} us, "
      f"envelope {1e6 * t_env:.2f} us (+{1e6 * (t_env - t_old):.2f} us, +{100 * (t_env / t_old - 1):.0f} %); "
      f"{100 * t_old * FS:.2f} % and {100 * t_env * FS:.2f} % of the {1e6 / FS:.0f} us sampling interval")
