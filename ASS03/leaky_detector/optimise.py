# Task 4 - offline search for the dynamic-threshold detector settings
# uses key-logged runs in leaky_detector/data/monitor/ if present, otherwise falls back to the 4 good_test recordings
# searches envelope cut-off, idle floor (2-3 ADC steps), exponential decay time constant, peak drop and baseline scale

from pathlib import Path
import sys
import numpy as np
import matplotlib.pyplot as plt

LEAKY_DIR = Path(__file__).resolve().parent
sys.path.append(str(LEAKY_DIR.parent)) # import iir_filter, filter_design, saveSVGPDF from ASS03
from iir_filter import IIRfilter
from filter_design import FS, SOS, RECORDINGS, load
from typing_speed import TypingSpeed, BASE_TAU, STARTUP, RATE_FC, LEVELS, lowpass, level
from saveSVGPDF import save_fig


N_FC = 35 # stage 1: log-spaced envelope cut-offs (plus the initial one)
N_CFG = 55 # stage 1: random dynamic-threshold settings per cut-off (36 x 55 = 1980 trials)
N_SEEDS = 4 # stage 2: coordinate-polish the top 4 distinct envelope cut-off basins from stage 1
FC_RANGE = (5, 150) # Hz, drawn evenly on a log scale
FLOOR_RANGE = (1.5, 15.0) # ADC steps (log scale): from just above quiet noise floor up to soft-touch rejection
TAU_RANGE = (0.002, 0.120) # s: exponential threshold drop time constant (2 to 120 ms, log scale)
DROP_RANGE = (0.15, 0.90) # fraction of detected peak to end peak tracking
BASE_RANGE = (0.0, 0.35) # gentle adaptive baseline fraction of slow activity (0 = flat floor)
INITIAL = (25.0, 2.0, 0.030, 0.60, 0.16) # current TypingSpeed defaults (env_fc, floor, decay_tau, drop, base_scale)

A = np.exp(-2 * np.pi * RATE_FC / FS) # pole of the rate low-pass
BASE_DECAY = float(np.exp(-1.0 / (BASE_TAU * FS)))


# load a key-logged monitorN.tsv saved by typing_monitor.py; returns None if the file has no key log
def load_monitor(path):
    with open(path) as f:
        header = [line[2:].strip() for line in f if line.startswith("#")]
    if len(header) < 3 or not header[1].startswith("keys:"):
        return None
    fs = float(header[0].split()[2])
    keys = np.array([int(line.split("\t")[0]) for line in header[2:] if line.strip()], dtype=int)
    if len(keys) < 2 or keys[-1] <= keys[0]:
        return None
    raw = np.loadtxt(path)[:, 0] # column 0 is raw ADC steps (0-1023)
    return raw, fs, keys


def build_rec(name, x, fs, keys):
    typed = (len(keys) - 1) / (keys[-1] - keys[0]) * fs * 12
    typing = (max(STARTUP, int(keys[0]) - int(0.5 * fs)), min(len(x), int(keys[-1]) + int(0.5 * fs)))
    window = ((int(keys[0]) + int(keys[-1])) // 2, int(keys[-1]))
    return (name, x, fs, len(keys), typed, typing, window)


# prefer key-logged live runs in leaky_detector/data/monitor/; fall back to the 4 reference recordings if none exist
recs = []
monitor_dir = LEAKY_DIR / "data" / "monitor"
for path in sorted(monitor_dir.glob("monitor*.tsv")):
    loaded = load_monitor(path)
    if loaded is not None:
        recs.append(build_rec(path.stem, *loaded))

if recs:
    print("Optimising on key-logged monitor runs:", ", ".join(f"{r[0]} ({r[3]} keys)" for r in recs))
else:
    print("No key-logged monitor runs found in leaky_detector/data/monitor/; using the 4 reference recordings")
    for speed in RECORDINGS:
        recs.append(build_rec(speed, *load(speed)))


# --- SCORING ---
# click sample indices: exact same dynamic-threshold rule as TypingSpeed.process (without re-running the IIR filters)
def clicks(env_list, floor, decay, drop, base_scale):
    thr = floor
    activity = 0.0
    tracking = False
    found = []
    for n in range(STARTUP, len(env_list)):
        env = env_list[n]
        s = activity * BASE_DECAY
        activity = env if env > s else s
        if tracking:
            if env > thr:
                thr = env
            elif env < drop * thr:
                tracking = False
        else:
            base = floor + base_scale * activity
            thr = base + (thr - base) * decay
            if env > thr:
                found.append(n)
                thr = env
                tracking = True
    return np.array(found, dtype=int)


# mean WPM over a window without running the rate low-pass: a click at sample c adds 0.5 (1 - A) A^(n - c)
# to every later output, and summing that geometric series over the window gives 0.5 (A^(n0 - c) - A^(end - c))
def mean_wpm(c, start, end):
    c = c[c < end]
    if not len(c):
        return 0.0
    n0 = np.maximum(c, start)
    return float(np.sum(0.5 * (A ** (n0 - c) - A ** (end - c))) / (end - start) * FS * 12)


# loss of one trial, lower is better: relative WPM error + relative keystroke error + 0.25 per click
# outside the typing window, averaged over the four recordings; also counts quiet false clicks and tiers right
def score(envs, floor, decay_tau, drop, base_scale):
    decay = float(np.exp(-1.0 / (decay_tau * FS)))
    loss, false, hits = 0.0, 0, 0
    for (speed, x, fs, n_keys, typed, typing, window), env_list in zip(recs, envs):
        c = clicks(env_list, floor, decay, drop, base_scale)
        inside = (c >= typing[0]) & (c <= typing[1])
        wpm = mean_wpm(c, *window)
        loss += abs(wpm - typed) / typed + abs(np.sum(inside) / 2 - n_keys) / n_keys + 0.25 * np.sum(~inside)
        false += int(np.sum(~inside))
        hits += int(level(wpm) == level(typed))
    return loss / len(recs), false, hits


# --- SEARCH ---
# band-pass and rectify each recording once: only the envelope and dynamic threshold change between trials
abs_ys = []
for rec in recs:
    chain = IIRfilter(SOS) # our filter, one sample at a time
    abs_ys.append([abs(chain.dofilter(v)) for v in rec[1]])

def make_envs(fc):
    out = []
    for abs_y in abs_ys:
        envelope = IIRfilter(lowpass(fc)) # 1st-order leaky integrator, as in TypingSpeed
        out.append([envelope.dofilter(v) for v in abs_y])
    return out


def rank_key(row):
    return row[5] + 0.5 * (row[7] < len(recs)) # prefer 4/4 tiers right, then lowest loss


rng = np.random.default_rng(42)
# Stage 1: broad sweep across log-spaced envelope cut-offs with random dynamic-threshold settings
fcs = [INITIAL[0]] + list(np.geomspace(*FC_RANGE, N_FC))
trials = [] # rows: env_fc, floor, decay_tau, drop, base_scale, loss, quiet false clicks, levels right
for idx, fc in enumerate(fcs):
    envs = make_envs(fc)
    floors = np.exp(rng.uniform(np.log(FLOOR_RANGE[0]), np.log(FLOOR_RANGE[1]), N_CFG))
    taus = np.exp(rng.uniform(np.log(TAU_RANGE[0]), np.log(TAU_RANGE[1]), N_CFG))
    drops = rng.uniform(*DROP_RANGE, N_CFG)
    scales = rng.uniform(*BASE_RANGE, N_CFG)
    if idx == 0:
        floors[0], taus[0], drops[0], scales[0] = INITIAL[1:] # trial 0 is the initial setting
    for fl, tau, dr, bs in zip(floors, taus, drops, scales):
        trial_loss, false, hits = score(envs, float(fl), float(tau), float(dr), float(bs))
        trials.append((fc, fl, tau, dr, bs, trial_loss, false, hits))

# Stage 2: coordinate polish around the top distinct envelope cut-off basins from Stage 1
seeds = []
for row in sorted(trials, key=rank_key):
    if all(abs(np.log(row[0] / s[0])) > 0.25 for s in seeds): # keep distinct log-spaced cut-off basins
        seeds.append(list(row))
        if len(seeds) == N_SEEDS:
            break

bounds = [FC_RANGE, FLOOR_RANGE, TAU_RANGE, DROP_RANGE, BASE_RANGE]
step_schedule = [(0.25, 0.25, 0.35, 0.10, 0.05), (0.10, 0.10, 0.15, 0.04, 0.02)] # multiplicative for log dims (0,1,2)
for cur in seeds:
    envs = make_envs(cur[0])
    for steps in step_schedule:
        for _ in range(2):
            for dim, step in enumerate(steps):
                lo, hi = bounds[dim]
                cands = (cur[dim] / (1 + step), cur[dim] * (1 + step)) if dim < 3 else (cur[dim] - step, cur[dim] + step)
                for val in cands:
                    cand = cur[:5]
                    cand[dim] = float(np.clip(val, lo, hi))
                    c_envs = make_envs(cand[0]) if dim == 0 else envs
                    trial_loss, false, hits = score(c_envs, *cand[1:])
                    row = [*cand, trial_loss, false, hits]
                    trials.append(tuple(row))
                    if rank_key(row) < rank_key(cur):
                        cur, envs = row, c_envs

trials = np.array(trials)
loss = trials[:, 5]
valid = (trials[:, 6] == 0) & (trials[:, 7] == len(recs))
best = trials[valid][np.argmin(loss[valid])] if np.any(valid) else trials[np.argmin(loss)]

for name, row in (("initial", trials[0]), ("best", best)):
    fc, fl, tau, dr, bs, trial_loss, false, hits = row
    print(f"{name}: env {fc:.1f} Hz, floor {fl:.2f}, decay {tau * 1000:.1f} ms, drop {dr:.2f}, "
          f"base {bs:.2f}, loss {trial_loss:.4f}, {false:.0f} quiet false clicks, {hits:.0f}/{len(recs)} levels right")

fc, fl, tau, dr, bs = best[:5]
print(f"\nRecommended typing_speed.py constants:\n"
      f"  ENV_FC = {fc:.1f}\n  FLOOR = {fl:.2f}\n  DECAY_TAU = {tau:.4f}\n  DROP = {dr:.2f}\n  BASE_SCALE = {bs:.2f}\n")


# --- PLOTS ---
# marginal loss sensitivity against each parameter, showing the lowest loss reached in each bin
fig1, axes1 = plt.subplots(1, 5, figsize=(13, 3.5), sharey=True, layout="constrained")
specs = [
    (0, "Env cut-off (Hz)", np.geomspace(*FC_RANGE, 15), 1.0, [5, 15, 40, 120]),
    (1, "Idle floor (steps)", np.geomspace(*FLOOR_RANGE, 15), 1.0, [2, 4, 8, 15]),
    (2, "Decay tau (ms)", np.geomspace(TAU_RANGE[0] * 1000, TAU_RANGE[1] * 1000, 15), 1000.0, [2, 10, 30, 100]),
    (3, "Peak drop", np.linspace(*DROP_RANGE, 13), 1.0, None),
    (4, "Baseline scale", np.linspace(*BASE_RANGE, 13), 1.0, None),
]
for ax, (col, label, edges, scale, log_ticks) in zip(axes1, specs):
    vals = trials[:, col] * scale
    ax.scatter(vals, loss, s=6, alpha=0.14, edgecolors="none", rasterized=True, label="Trials")
    centres, lowest = [], []
    for e0, e1 in zip(edges[:-1], edges[1:]):
        inside = (vals >= e0) & (vals < e1)
        if np.any(inside):
            centres.append(np.sqrt(e0 * e1) if log_ticks else (e0 + e1) / 2)
            lowest.append(np.min(loss[inside]))
    ax.plot(centres, lowest, "k-o", markersize=3, label="Lowest loss")
    ax.axvline(trials[0, col] * scale, color="tab:red", linestyle="--", label="Initial")
    ax.axvline(best[col] * scale, color="tab:green", label="Optimised")
    if log_ticks:
        ax.set_xscale("log")
        ax.set_xticks(log_ticks)
        ax.set_xticklabels([str(t) for t in log_ticks])
        ax.xaxis.set_minor_formatter(plt.NullFormatter())
    ax.set_xlabel(label)
axes1[0].set_ylim(0, min(1.4 * np.percentile(loss, 75), np.max(loss)))
axes1[0].set_ylabel("Loss (lower is better)")
axes1[0].legend(loc="upper right", fontsize=7)
fig1.suptitle(f"Dynamic-threshold detector sensitivity ({len(trials)} random trials)")

# WPM replay of the initial and optimised settings through the real-time TypingSpeed class
ncols = min(2, len(recs))
nrows = int(np.ceil(len(recs) / ncols))
fig2, axes2 = plt.subplots(nrows, ncols, figsize=(5.5 * ncols, 3.2 * nrows), sharey=True, layout="constrained", squeeze=False)
for ax, (speed, x, fs, n_keys, typed, typing, window) in zip(axes2.flat, recs):
    for params, style, name in ((trials[0, :5], "--", "Initial"), (best[:5], "-", "Optimised")):
        fc, fl, tau, dr, bs = params
        monitor = TypingSpeed(fc, fl, tau, dr, bs)
        wpm, keystrokes = [], 0.0
        for v in x:
            y, env, thr, click = monitor.process(v)
            keystrokes += click # a click is 0.5 keystrokes
            wpm.append(monitor.wpm)
        ax.plot(np.arange(len(x)) / fs, wpm, style,
                label=f"{name} ({fc:.0f} Hz, floor {fl:.1f}, tau {tau * 1000:.0f} ms)")
        print(f"{speed}, {name.lower()}: {keystrokes:.1f}/{n_keys} ({100 * keystrokes / n_keys:.0f}%), "
              f"{np.mean(wpm[window[0]:window[1]]):.1f} WPM (key log {typed:.1f})")

    ax.axhline(typed, color="tab:red", linestyle=":", label="Key log WPM")
    ax.axvspan(window[0] / fs, window[1] / fs, color="grey", alpha=0.12, label="Evaluation window")
    for limit, tier in LEVELS:
        ax.axhline(limit, color="k", linestyle=":", linewidth=0.6, alpha=0.4)
        ax.text(0.02, limit + 1, tier, va="bottom", transform=ax.get_yaxis_transform(), fontsize=7, alpha=0.65)
    ax.set_title(f"{speed.capitalize()} ({n_keys} keys, key log: {typed:.0f} WPM)")
for ax in axes2.flat[len(recs):]:
    ax.set_visible(False)
for ax in axes2[-1]:
    ax.set_xlabel("Time (s)")
for ax in axes2[:, 0]:
    ax.set_ylabel("Speed (WPM)")
axes2[0, 0].legend(loc="upper right", fontsize=7.5)
fig2.suptitle("WPM replay: initial vs optimised dynamic-threshold detector")

save_fig(fig1, "leaky_opt_sensitivity")
save_fig(fig2, "leaky_opt_comparison")
plt.show()
