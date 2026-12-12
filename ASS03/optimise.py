# Task 1 - search for the band-pass edges and the click threshold (offline, random trials)
# every trial is scored on the four recordings that the accuracy is later measured on,
# so the result is tuned to this keyboard, typist and room

import numpy as np
import matplotlib.pyplot as plt
from scipy import signal
from iir_filter import IIRfilter
from filter_design import FS, RECORDINGS, load
from typing_speed import TypingSpeed, HOLDOFF, RATE_FC, LEVELS, level
from saveSVGPDF import save_fig


N_PAIRS = 150 # random (LOW, HIGH) pairs, plus the initial pair
N_THR = 12 # random thresholds per pair: 151 x 12 = 1812 trials
LOW_RANGE = (30, 220) # Hz
HIGH_RANGE = (180, 490) # Hz, below Nyquist (502 Hz)
MIN_BW = 60 # Hz, narrowest pass band
THR_RANGE = (8, 120) # ADC steps
INITIAL = (100, 450, 25) # hand-tuned LOW, HIGH, THRESHOLD before the search
START = int(0.1 * FS) # start-up hold-off, as in TypingSpeed
A = np.exp(-2*np.pi*RATE_FC/FS) # pole of the rate low-pass

# per recording: samples, fs, keys logged, key log WPM, typing window (keys +- 0.5 s), WPM window (2nd half of the phrase)
recs = []
for speed in RECORDINGS:
    x, fs, keys = load(speed)
    typed = (len(keys) - 1) / (keys[-1] - keys[0]) * fs * 12
    typing = (max(START, keys[0] - int(0.5 * fs)), min(len(x), keys[-1] + int(0.5 * fs)))
    window = ((keys[0] + keys[-1]) // 2, keys[-1])
    recs.append((speed, x, fs, len(keys), typed, typing, window))


# --- SCORING ---
# click samples in |band-pass|: the same threshold and hold-off rule as TypingSpeed.process
def clicks(abs_y, threshold):
    found = []
    next_ok = START
    for i in np.flatnonzero(abs_y > threshold):
        if i >= next_ok:
            found.append(i)
            next_ok = i + HOLDOFF + 1
    return np.array(found)

# mean WPM over a window without running the rate low-pass: a click at sample c adds 0.5 (1 - A) A^(n - c)
# to every later output, and summing that geometric series over the window gives 0.5 (A^(n0 - c) - A^(end - c))
def mean_wpm(c, start, end):
    c = c[c < end]
    n0 = np.maximum(c, start)
    return np.sum(0.5 * (A**(n0 - c) - A**(end - c))) / (end - start) * FS * 12

# loss of one trial, lower is better: relative WPM error + relative keystroke error + 0.25 per click
# outside the typing, averaged over the recordings; also counts those clicks and the levels that are right
def score(abs_ys, threshold):
    loss, false, hits = 0, 0, 0
    for (speed, x, fs, n_keys, typed, typing, window), abs_y in zip(recs, abs_ys):
        c = clicks(abs_y, threshold)
        inside = (c >= typing[0]) & (c <= typing[1])
        wpm = mean_wpm(c, *window)
        loss += abs(wpm - typed) / typed + abs(np.sum(inside) / 2 - n_keys) / n_keys + 0.25 * np.sum(~inside)
        false += np.sum(~inside)
        hits += level(wpm) == level(typed)
    return loss / len(recs), false, hits


# --- SEARCH ---
rng = np.random.default_rng(42)
pairs = [INITIAL[:2]] # trial 0 is the initial setting
while len(pairs) <= N_PAIRS:
    low, high = rng.uniform(*LOW_RANGE), rng.uniform(*HIGH_RANGE)
    if high - low >= MIN_BW:
        pairs.append((low, high))

trials = [] # rows: LOW, HIGH, THRESHOLD, loss, quiet false clicks, levels right
for low, high in pairs:
    sos = signal.butter(4, [low, high], 'bandpass', fs=FS, output='sos') # as in filter_design.py
    abs_ys = []
    for rec in recs:
        chain = IIRfilter(sos) # our filter, one sample at a time; filtered once per pair, then every threshold reuses it
        abs_ys.append(np.abs([chain.dofilter(v) for v in rec[1]]))
    thresholds = rng.uniform(*THR_RANGE, size=N_THR)
    if not trials:
        thresholds[0] = INITIAL[2]
    for threshold in thresholds:
        loss, false, hits = score(abs_ys, threshold)
        trials.append((low, high, threshold, loss, false, hits))
trials = np.array(trials)
loss = trials[:, 3]
best = trials[np.argmin(loss)]

for name, (low, high, threshold, trial_loss, false, hits) in (("initial", trials[0]), ("best", best)):
    print(f"{name}: {low:.1f}-{high:.1f} Hz, threshold {threshold:.1f}, loss {trial_loss:.4f}, "
          f"{false:.0f} quiet false clicks, {hits:.0f}/4 levels right")


# --- PLOTS ---
# loss against each parameter, with the lowest loss reached in each of 17 bins
fig1, axes1 = plt.subplots(1, 3, figsize=(10.5, 3.6), sharey=True, layout="constrained")
labels = ["Low cut-off (Hz)", "High cut-off (Hz)", "Threshold (ADC steps)"]
for column, (ax, label, (lo, hi)) in enumerate(zip(axes1, labels, [LOW_RANGE, HIGH_RANGE, THR_RANGE])):
    ax.scatter(trials[:, column], loss, s=6, alpha=0.14, edgecolors="none", rasterized=True, label="Trials")
    edges = np.linspace(lo, hi, 18)
    centres = (edges[:-1] + edges[1:]) / 2
    lowest = [np.min(loss[(trials[:, column] >= e0) & (trials[:, column] < e1)]) for e0, e1 in zip(edges[:-1], edges[1:])]
    ax.plot(centres, lowest, "k-o", markersize=3.5, label="Lowest loss per bin")
    ax.axvline(trials[0, column], color="tab:red", linestyle="--", label="Initial")
    ax.axvline(best[column], color="tab:green", label="Optimised")
    ax.set_xlabel(label)
axes1[0].set_ylim(0, min(1.4 * np.percentile(loss, 75), np.max(loss)))
axes1[0].set_ylabel("Loss (lower is better)")
axes1[0].legend(loc="upper right", fontsize=7.5)
fig1.suptitle(f"Parameter sensitivity ({len(trials)} random trials)")

# WPM of the initial and the optimised settings, replayed through the real-time code
fig2, axes2 = plt.subplots(2, 2, figsize=(10.5, 6.2), sharey=True, layout="constrained")
for ax, (speed, x, fs, n_keys, typed, typing, window) in zip(axes2.flat, recs):
    for (low, high, threshold), style, name in ((trials[0, :3], "--", "Initial"), (best[:3], "-", "Optimised")):
        monitor = TypingSpeed(signal.butter(4, [low, high], 'bandpass', fs=FS, output='sos'), threshold)
        wpm, keystrokes = [], 0
        for v in x:
            y, click = monitor.process(v)
            keystrokes += click # a click is 0.5 keystrokes
            wpm.append(monitor.wpm)
        ax.plot(np.arange(len(x)) / fs, wpm, style, label=f"{name} ({low:.0f}-{high:.0f} Hz, threshold {threshold:.0f})")
        print(f"{speed}, {name.lower()}: {keystrokes:.1f} of {n_keys} keystrokes, "
              f"{np.mean(wpm[window[0]:window[1]]):.1f} WPM (key log {typed:.1f})")

    ax.axhline(typed, color="tab:red", linestyle=":", label="Key log WPM")
    ax.axvspan(window[0] / fs, window[1] / fs, color="grey", alpha=0.12, label="Evaluation window")
    for limit, tier in LEVELS:
        ax.axhline(limit, color="k", linestyle=":", linewidth=0.6, alpha=0.4)
        ax.text(0.02, limit + 1, tier, va="bottom", transform=ax.get_yaxis_transform(), fontsize=7, alpha=0.65)
    ax.set_title(f"{speed.capitalize()} (key log: {typed:.0f} WPM)")
for ax in axes2[1]:
    ax.set_xlabel("Time (s)")
for ax in axes2[:, 0]:
    ax.set_ylabel("Speed (WPM)")
axes2[0, 0].legend(loc="upper right", fontsize=7.5)
fig2.suptitle("WPM replay: initial vs optimised settings")

save_fig(fig1, "t1_opt_sensitivity")
save_fig(fig2, "t1_opt_comparison")
plt.show()
