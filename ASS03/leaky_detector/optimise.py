# Task 4 - search for the click detector settings (offline, random trials): envelope cut-off, trigger and re-arm
# the band-pass stays as designed in filter_design.py; every trial is scored on the four recordings that the
# accuracy is later measured on, so the result is tuned to this keyboard, typist and room

import numpy as np
import matplotlib.pyplot as plt
from iir_filter import IIRfilter
from filter_design import FS, SOS, RECORDINGS, load
from typing_speed import TypingSpeed, RATE_FC, LEVELS, lowpass, level
from saveSVGPDF import save_fig


N_FC = 150 # random envelope cut-offs, plus the initial one
N_THR = 60 # random (trigger, re-arm) pairs per cut-off: 151 x 60 = 9060 trials
FC_RANGE = (5, 200) # Hz, drawn evenly on a log scale
TRIGGER_RANGE = (2, 40) # ADC steps
REARM_RANGE = (0.05, 0.95) # re-arm as a fraction of the trigger, so it is always below it
INITIAL = (40, 12, 8) # first hand-picked envelope cut-off (Hz), trigger and re-arm (ADC steps)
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
# click samples: the same trigger and re-arm rule as TypingSpeed.process, but jumping from event to event
# instead of stepping through every sample: a click at the first sample above the trigger, re-arm at the
# first sample after it below the re-arm level, the next click at the first sample after that above the trigger
def clicks(env, trigger, rearm):
    ups = np.flatnonzero(env > trigger)
    downs = np.flatnonzero(env < rearm)
    found = []
    i = np.searchsorted(ups, START) # first sample above the trigger after the start-up hold-off
    while i < len(ups):
        found.append(ups[i])
        j = np.searchsorted(downs, ups[i]) # re-arm after this click
        if j == len(downs):
            break
        i = np.searchsorted(ups, downs[j]) # next click after the re-arm
    return np.array(found)

# mean WPM over a window without running the rate low-pass: a click at sample c adds 0.5 (1 - A) A^(n - c)
# to every later output, and summing that geometric series over the window gives 0.5 (A^(n0 - c) - A^(end - c))
def mean_wpm(c, start, end):
    c = c[c < end]
    n0 = np.maximum(c, start)
    return np.sum(0.5 * (A**(n0 - c) - A**(end - c))) / (end - start) * FS * 12

# loss of one trial, lower is better: relative WPM error + relative keystroke error + 0.25 per click
# outside the typing, averaged over the recordings; also counts those clicks and the levels that are right
def score(envs, trigger, rearm):
    loss, false, hits = 0, 0, 0
    for (speed, x, fs, n_keys, typed, typing, window), env in zip(recs, envs):
        c = clicks(env, trigger, rearm)
        inside = (c >= typing[0]) & (c <= typing[1])
        wpm = mean_wpm(c, *window)
        loss += abs(wpm - typed) / typed + abs(np.sum(inside) / 2 - n_keys) / n_keys + 0.25 * np.sum(~inside)
        false += np.sum(~inside)
        hits += level(wpm) == level(typed)
    return loss / len(recs), false, hits


# --- SEARCH ---
# band-pass and rectify each recording once: only the envelope and the thresholds change between trials
abs_ys = []
for rec in recs:
    chain = IIRfilter(SOS) # our filter, one sample at a time
    abs_ys.append(np.abs([chain.dofilter(v) for v in rec[1]]))

rng = np.random.default_rng(42)
fcs = [INITIAL[0]] + list(np.exp(rng.uniform(np.log(FC_RANGE[0]), np.log(FC_RANGE[1]), N_FC)))
trials = [] # rows: envelope cut-off, trigger, re-arm, loss, quiet false clicks, levels right
for fc in fcs:
    envs = []
    for abs_y in abs_ys:
        envelope = IIRfilter(lowpass(fc)) # the leaky integrator, as in TypingSpeed
        envs.append(np.array([envelope.dofilter(v) for v in abs_y]))
    triggers = rng.uniform(*TRIGGER_RANGE, N_THR)
    rearms = triggers * rng.uniform(*REARM_RANGE, N_THR)
    if not trials:
        triggers[0], rearms[0] = INITIAL[1:] # trial 0 is the initial setting
    for trigger, rearm in zip(triggers, rearms):
        loss, false, hits = score(envs, trigger, rearm)
        trials.append((fc, trigger, rearm, loss, false, hits))
trials = np.array(trials)
loss = trials[:, 3]
best = trials[np.argmin(loss)]

for name, (fc, trigger, rearm, trial_loss, false, hits) in (("initial", trials[0]), ("best", best)):
    print(f"{name}: envelope {fc:.1f} Hz, trigger {trigger:.1f}, re-arm {rearm:.1f}, loss {trial_loss:.4f}, "
          f"{false:.0f} quiet false clicks, {hits:.0f}/4 levels right")


# --- PLOTS ---
# loss against each setting, with the lowest loss reached in each of 17 bins
fig1, axes1 = plt.subplots(1, 3, figsize=(10.5, 3.6), sharey=True, layout="constrained")
specs = [("Envelope cut-off (Hz)", np.geomspace(*FC_RANGE, 18)), ("Trigger (ADC steps)", np.linspace(*TRIGGER_RANGE, 18)),
         ("Re-arm (ADC steps)", np.linspace(0, TRIGGER_RANGE[1], 18))]
for column, (ax, (label, edges)) in enumerate(zip(axes1, specs)):
    ax.scatter(trials[:, column], loss, s=6, alpha=0.14, edgecolors="none", rasterized=True, label="Trials")
    centres, lowest = [], []
    for e0, e1 in zip(edges[:-1], edges[1:]):
        inside = (trials[:, column] >= e0) & (trials[:, column] < e1)
        if np.any(inside): # high re-arm bins can be empty (re-arm is below the trigger)
            centres.append((e0 + e1) / 2)
            lowest.append(np.min(loss[inside]))
    ax.plot(centres, lowest, "k-o", markersize=3.5, label="Lowest loss per bin")
    ax.axvline(trials[0, column], color="tab:red", linestyle="--", label="Initial")
    ax.axvline(best[column], color="tab:green", label="Optimised")
    ax.set_xlabel(label)
axes1[0].set_xscale("log")
axes1[0].set_ylim(0, min(1.4 * np.percentile(loss, 75), np.max(loss)))
axes1[0].set_ylabel("Loss (lower is better)")
axes1[0].legend(loc="upper right", fontsize=7.5)
fig1.suptitle(f"Click detector sensitivity ({len(trials)} random trials)")

# WPM of the initial and the optimised settings, replayed through the real-time code
fig2, axes2 = plt.subplots(2, 2, figsize=(10.5, 6.2), sharey=True, layout="constrained")
for ax, (speed, x, fs, n_keys, typed, typing, window) in zip(axes2.flat, recs):
    for (fc, trigger, rearm), style, name in ((trials[0, :3], "--", "Initial"), (best[:3], "-", "Optimised")):
        monitor = TypingSpeed(fc, trigger, rearm)
        wpm, keystrokes = [], 0
        for v in x:
            y, env, click = monitor.process(v)
            keystrokes += click # a click is 0.5 keystrokes
            wpm.append(monitor.wpm)
        ax.plot(np.arange(len(x)) / fs, wpm, style, label=f"{name} ({fc:.1f} Hz, trigger {trigger:.1f}, re-arm {rearm:.1f})")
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
fig2.suptitle("WPM replay: initial vs optimised click detector")

save_fig(fig1, "leaky_opt_sensitivity")
save_fig(fig2, "leaky_opt_comparison")
plt.show()
