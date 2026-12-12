# Cost, accuracy and robustness comparison: dynamic-threshold leaky detector vs fixed hold-off detector
# run from anywhere: python ASS03/leaky_detector/leaky_cost.py

from pathlib import Path
import sys
import time
import importlib.util
import numpy as np
import matplotlib.pyplot as plt

ASS03_DIR = Path(__file__).resolve().parent.parent
sys.path.append(str(ASS03_DIR)) # import iir_filter, filter_design, saveSVGPDF from ASS03
from iir_filter import IIRfilter
from filter_design import FS, SOS, RECORDINGS, load
from typing_speed import TypingSpeed as Dynamic, ENV_FC, FLOOR, DECAY_TAU, STARTUP, RATE_FC, lowpass, level
from saveSVGPDF import save_fig

spec = importlib.util.spec_from_file_location("holdoff", ASS03_DIR / "typing_speed.py") # fixed hold-off detector in ASS03
holdoff = importlib.util.module_from_spec(spec)
spec.loader.exec_module(holdoff)


A_RATE = np.exp(-2 * np.pi * RATE_FC / FS) # pole of the rate low-pass


# click sample indices of one detector over one recording
def run_clicks(monitor, x):
    return np.array([i for i, v in enumerate(x) if monitor.process(v)[-1] > 0], dtype=int)


# mean WPM over a window from click indices (matches the rate low-pass output)
def mean_wpm(c, start, end):
    c = c[c < end]
    if not len(c):
        return 0.0
    n0 = np.maximum(c, start)
    return float(np.sum(0.5 * (A_RATE ** (n0 - c) - A_RATE ** (end - c))) / (end - start) * FS * 12)


# best time per sample of process() over a recording (fresh detector each repeat; fastest repeat has least jitter)
def time_it(make, x, repeats=7):
    best = np.inf
    for _ in range(repeats):
        monitor = make()
        t0 = time.perf_counter()
        for v in x:
            monitor.process(v)
        best = min(best, (time.perf_counter() - t0) / len(x))
    return best


# --- ARITHMETIC AND DELAY (theory) ---
print("per sample: hold-off 5 sections (4 band-pass + rate) = 25 multiplies, 20 adds, 1 compare")
print("            dynamic  6 sections (+ leaky envelope) + adaptive threshold = 33 multiplies, 26 adds, 4 compares")
a = np.exp(-2 * np.pi * ENV_FC / FS) # pole of the matched-z 1st order low-pass
gain = lambda f: (1 - a) / abs(1 - a * np.exp(-2j * np.pi * f / FS))
print(f"envelope {ENV_FC} Hz: pole {a:.3f}, time constant {1000 / (2 * np.pi * ENV_FC):.1f} ms, "
      f"group delay at DC a/(1-a) = {a / (1 - a):.2f} samples = {1000 * a / (1 - a) / FS:.2f} ms, "
      f"gain at 204 Hz {20 * np.log10(gain(204)):.1f} dB (lowest ripple of |band-pass|: 2 x 102 Hz)")
print(f"dynamic threshold: idle floor {FLOOR:g} ADC steps, exponential drop tau {DECAY_TAU * 1000:.0f} ms")
print(f"rate low-pass {RATE_FC} Hz: group delay at DC {A_RATE / (1 - A_RATE) / FS:.2f} s (both detectors)")


# --- REPLAY (nominal recordings) ---
print("\nrecording: keystrokes detected (logged), quiet false clicks, monitor WPM (key log), median click delay")
recs = []
for speed in RECORDINGS:
    x, fs, keys = load(speed)
    typed = (len(keys) - 1) / (keys[-1] - keys[0]) * fs * 12
    typing = (max(STARTUP, keys[0] - int(0.5 * fs)), min(len(x), keys[-1] + int(0.5 * fs)))
    window = ((keys[0] + keys[-1]) // 2, keys[-1])
    bp = IIRfilter(SOS)
    y = np.array([bp.dofilter(v) for v in x])
    recs.append((speed, x, y, fs, keys, typed, typing, window))

    ref = run_clicks(holdoff.TypingSpeed(), x)
    dyn = run_clicks(Dynamic(), x)
    near = [c - ref[np.argmin(np.abs(ref - c))] for c in dyn if len(ref) and np.min(np.abs(ref - c)) < 0.03 * fs]

    ho_false = int(np.sum((ref < typing[0]) | (ref > typing[1])))
    dyn_false = int(np.sum((dyn < typing[0]) | (dyn > typing[1])))
    print(f"{speed:6s}: hold-off {len(ref) / 2:4.1f} ({len(keys)}), {ho_false} false, "
          f"{mean_wpm(ref, *window):4.1f} WPM ({typed:4.1f}) | "
          f"dynamic {len(dyn) / 2:4.1f} ({len(keys)}), {dyn_false} false, "
          f"{mean_wpm(dyn, *window):4.1f} WPM, delay {1000 * np.median(near) / fs:+.1f} ms")


# --- AMPLITUDE-SCALING ROBUSTNESS (softer vs heavier typing / keyboard coupling) ---
# scaling the AC component (x - mean(x)) scales the linear band-pass output identically while keeping DC bias intact
scales = [0.4, 0.6, 0.8, 1.0, 1.25, 1.5, 2.0]
ho_loss, dyn_loss = [], []
ho_keys, dyn_keys = [], []
print("\namplitude scaling (simulating softer/louder typing or different piezo coupling):")
for scale in scales:
    losses = {"ho": 0.0, "dyn": 0.0}
    hits = {"ho": 0, "dyn": 0}
    counts = {"ho": [], "dyn": []}
    for speed, x, y, fs, keys, typed, typing, window in recs:
        dc = float(np.mean(x))
        xs = dc + (x - dc) * scale
        for tag, make in (("ho", holdoff.TypingSpeed), ("dyn", Dynamic)):
            c = run_clicks(make(), xs)
            inside = (c >= typing[0]) & (c <= typing[1])
            det = float(np.sum(inside)) / 2
            wpm = mean_wpm(c, *window)
            losses[tag] += abs(wpm - typed) / typed + abs(det - len(keys)) / len(keys) + 0.25 * np.sum(~inside)
            hits[tag] += int(level(wpm) == level(typed))
            counts[tag].append(det)
    ho_loss.append(losses["ho"] / len(recs))
    dyn_loss.append(losses["dyn"] / len(recs))
    ho_keys.append(counts["ho"])
    dyn_keys.append(counts["dyn"])
    print(f"  {scale:4.2f}x: hold-off loss {ho_loss[-1]:.4f} ({hits['ho']}/4 tiers, keys {np.mean(counts['ho']):4.1f}) | "
          f"dynamic loss {dyn_loss[-1]:.4f} ({hits['dyn']}/4 tiers, keys {np.mean(counts['dyn']):4.1f})")


# --- RUN TIME (measured, this machine) ---
x_ultra = recs[-1][1]
t_old = time_it(holdoff.TypingSpeed, x_ultra)
t_dyn = time_it(Dynamic, x_ultra)
print(f"\nprocess() per sample, best of 7 over the ultra recording: hold-off {1e6 * t_old:.2f} us, "
      f"dynamic {1e6 * t_dyn:.2f} us (+{1e6 * (t_dyn - t_old):.2f} us, +{100 * (t_dyn / t_old - 1):.0f} %); "
      f"{100 * t_old * FS:.2f} % and {100 * t_dyn * FS:.2f} % of the {1e6 / FS:.0f} us sampling interval")


# --- PLOT ---
ho_keys = np.array(ho_keys)
dyn_keys = np.array(dyn_keys)
fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(10.5, 3.8), layout="constrained")

ax1.plot(scales, ho_loss, "o--", label="Fixed hold-off (|y| > 20, 40 ms)")
ax1.plot(scales, dyn_loss, "s-", label="Dynamic threshold (leaky env)")
ax1.axvline(1.0, color="k", linestyle=":", alpha=0.5)
ax1.set_title("Combined loss vs signal amplitude")
ax1.set_xlabel("Amplitude scale relative to calibration")
ax1.set_ylabel("Loss (lower is better)")
ax1.legend()

ax2.plot(scales, np.mean(ho_keys, axis=1), "o--", label="Fixed hold-off (mean)")
ax2.fill_between(scales, np.min(ho_keys, axis=1), np.max(ho_keys, axis=1), alpha=0.15)
ax2.plot(scales, np.mean(dyn_keys, axis=1), "s-", label="Dynamic threshold (mean)")
ax2.fill_between(scales, np.min(dyn_keys, axis=1), np.max(dyn_keys, axis=1), alpha=0.18)
ax2.axhline(32, color="k", linestyle=":", label="True count (32 keys)")
ax2.set_title("Detected keystrokes vs amplitude")
ax2.set_xlabel("Amplitude scale relative to calibration")
ax2.set_ylabel("Detected keystrokes")
ax2.legend(loc="upper left")

save_fig(fig, "leaky_robustness")
plt.show()
