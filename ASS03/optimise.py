# Monte Carlo optimisation of band-pass cut-offs (LOW, HIGH) and click THRESHOLD
# Uses the ASS03 IIR filter design (4th-order Butterworth SOS + matched-z 1st-order rate LPF)
# across all 4 controlled recordings in data/recordings/.

import time
import numpy as np
import matplotlib.pyplot as plt
from scipy import signal
from iir_filter import IIRfilter
from filter_design import FS, RECORDINGS, load
from typing_speed import HOLDOFF, RATE_FC, LEVELS, lowpass, level
from saveSVGPDF import save_fig

# --- Search settings ---
SEED = 42
N_BP_TRIALS = 150       # random (LOW, HIGH) filter pairs
N_THR_PER_BP = 12       # random THRESHOLD values tested per filtered pair -> 1800 total trials
LOW_RANGE = (30.0, 220.0)     # Hz (stay above DC/drift and below main click band)
HIGH_RANGE = (180.0, 490.0)   # Hz (stay below Nyquist = FS / 2 ~ 502.25 Hz)
MIN_BW = 60.0                 # minimum passband width (HIGH - LOW) in Hz
THR_RANGE = (8.0, 120.0)      # ADC steps
ORDER = 4                     # matches filter_design.py: butter(4, ..., 'bandpass') = 4 SOS sections
START_HOLDOFF = int(0.1 * FS) # matches TypingSpeed.__init__ start-up blanking
BASELINE = (100.0, 450.0, 25.0) # initial hand-tuned settings before Monte Carlo sweep

A_RATE = float(np.exp(-2 * np.pi * RATE_FC / FS))


def filter_recording(x, sos):
    """Run one recording through our real-time IIRfilter one sample at a time."""
    chain = IIRfilter(sos)
    return np.fromiter((chain.dofilter(v) for v in x), dtype=float, count=len(x))


def detect_clicks(abs_y, threshold):
    """Exact match to TypingSpeed.process() click indices (hold-off + start-up blanking)."""
    above = np.flatnonzero(abs_y[START_HOLDOFF:] > threshold) + START_HOLDOFF
    clicks = []
    next_ok = START_HOLDOFF
    for idx in above:
        if idx >= next_ok:
            clicks.append(int(idx))
            next_ok = int(idx) + HOLDOFF + 1
    return np.asarray(clicks, dtype=int)


def mean_wpm_exact(clicks, start, end):
    """Exact mean WPM of IIRfilter(lowpass(RATE_FC)) over [start, end) without re-looping."""
    c = clicks[clicks < end]
    if len(c) == 0:
        return 0.0
    n0 = np.maximum(c, start)
    return float(0.5 * np.sum(A_RATE ** (n0 - c) - A_RATE ** (end - c)) / (end - start) * FS * 12)


def replay_full(x, sos, threshold):
    """Sample-by-sample replay using our IIRfilter classes (identical to typing_speed.py)."""
    bp = IIRfilter(sos)
    rate = IIRfilter(lowpass(RATE_FC))
    holdoff = START_HOLDOFF
    n = len(x)
    y_out = np.empty(n)
    clicks = np.zeros(n)
    wpm_out = np.empty(n)
    for i, v in enumerate(x):
        y = bp.dofilter(v)
        c = 0.0
        if holdoff:
            holdoff -= 1
        elif abs(y) > threshold:
            c = 0.5
            holdoff = HOLDOFF
        y_out[i] = y
        clicks[i] = c
        wpm_out[i] = rate.dofilter(c) * FS * 12
    return y_out, clicks, wpm_out


def load_all_recordings():
    """Load all 4 recordings and precompute ground-truth key ranges and WPM."""
    data = {}
    for speed in RECORDINGS:
        x, fs, keys = load(speed)
        typed_wpm = (len(keys) - 1) / (keys[-1] - keys[0]) * fs * 12
        margin = int(0.5 * fs)
        data[speed] = {
            "x": x,
            "fs": fs,
            "keys": keys,
            "n_keys": len(keys),
            "typed_wpm": typed_wpm,
            "true_level": level(typed_wpm),
            "type_start": max(START_HOLDOFF, int(keys[0]) - margin),
            "type_end": min(len(x), int(keys[-1]) + margin),
            "wpm_start": (int(keys[0]) + int(keys[-1])) // 2,
            "wpm_end": int(keys[-1]),
        }
    return data


def evaluate_threshold(filtered_abs, data, threshold):
    """Score one threshold across all 4 recordings. Lower loss is better."""
    losses = []
    wpm_errs = []
    key_errs = []
    quiet_fps = 0
    level_hits = 0

    for speed in RECORDINGS:
        d = data[speed]
        clicks = detect_clicks(filtered_abs[speed], threshold)

        in_typing = (clicks >= d["type_start"]) & (clicks <= d["type_end"])
        det_keys = float(np.sum(in_typing)) / 2.0
        q_fp = int(np.sum(~in_typing))
        quiet_fps += q_fp

        est_wpm = mean_wpm_exact(clicks, d["wpm_start"], d["wpm_end"])
        wpm_err = abs(est_wpm - d["typed_wpm"]) / d["typed_wpm"]
        key_err = abs(det_keys - d["n_keys"]) / d["n_keys"]
        if level(est_wpm) == d["true_level"]:
            level_hits += 1

        # Penalise WPM error, keystroke count error, and any false clicks during silence
        losses.append(wpm_err + key_err + 0.25 * q_fp)
        wpm_errs.append(abs(est_wpm - d["typed_wpm"]))
        key_errs.append(abs(det_keys - d["n_keys"]))

    return (
        float(np.mean(losses)),
        float(np.mean(wpm_errs)),
        float(np.mean(key_errs)),
        quiet_fps,
        level_hits,
    )


def sample_bandpass_pairs(rng, n_trials):
    """Draw random valid (low, high) pairs with high - low >= MIN_BW."""
    pairs = [(BASELINE[0], BASELINE[1])] # trial 0 is always the current baseline
    while len(pairs) < n_trials + 1:
        low = float(rng.uniform(*LOW_RANGE))
        high = float(rng.uniform(*HIGH_RANGE))
        if high - low >= MIN_BW:
            pairs.append((low, high))
    return pairs


def run_monte_carlo(data):
    """Sweep (LOW, HIGH, THRESHOLD) via Monte Carlo sampling over all 4 recordings."""
    rng = np.random.default_rng(SEED)
    bp_pairs = sample_bandpass_pairs(rng, N_BP_TRIALS)
    results = []
    t0 = time.perf_counter()

    for idx, (low, high) in enumerate(bp_pairs):
        sos = signal.butter(ORDER, [low, high], "bandpass", fs=FS, output="sos")
        filtered_abs = {s: np.abs(filter_recording(data[s]["x"], sos)) for s in RECORDINGS}

        # Quiet noise floor across all 4 recordings (after start-up transient)
        quiet_max = max(
            float(np.max(filtered_abs[s][START_HOLDOFF : data[s]["type_start"]]))
            for s in RECORDINGS
        )

        # Sample thresholds: mix of global range and adaptive range around the quiet floor
        thrs = list(rng.uniform(*THR_RANGE, size=N_THR_PER_BP))
        if idx == 0:
            thrs[0] = BASELINE[2]

        for thr in thrs:
            loss, mae_wpm, mae_keys, q_fp, lvl_hits = evaluate_threshold(filtered_abs, data, thr)
            results.append((low, high, float(thr), loss, mae_wpm, mae_keys, q_fp, lvl_hits, quiet_max))

        if (idx + 1) % 25 == 0 or idx == len(bp_pairs) - 1:
            elapsed = time.perf_counter() - t0
            print(f"Filtered {idx + 1}/{len(bp_pairs)} band-pass pairs ({len(results)} trials) in {elapsed:.1f} s")

    cols = ["low", "high", "thr", "loss", "mae_wpm", "mae_keys", "q_fp", "lvl_hits", "quiet_max"]
    dtype = [(c, float) for c in cols]
    return np.array(results, dtype=dtype)


def print_summary(res, data):
    """Print baseline, top-10 Monte Carlo trials, and per-recording replay verification."""
    order = np.argsort(res["loss"])
    best = res[order[0]]
    base = res[0]

    print("\n=== Top 10 Monte Carlo Parameter Sets ===")
    print(f"{'Rank':>4} {'LOW (Hz)':>9} {'HIGH (Hz)':>10} {'THR':>7} {'Loss':>8} {'WPM MAE':>8} {'Key MAE':>8} {'Quiet FP':>9} {'Levels':>7}")
    for rank, r in enumerate(res[order[:10]], start=1):
        print(f"{rank:4d} {r['low']:9.1f} {r['high']:10.1f} {r['thr']:7.1f} {r['loss']:8.4f} "
              f"{r['mae_wpm']:8.2f} {r['mae_keys']:8.2f} {int(r['q_fp']):9d} {int(r['lvl_hits']):4d}/4")

    print("\n=== Baseline vs. Optimal (Full Sample-by-Sample IIR Replay) ===")
    print(f"Baseline: LOW={base['low']:.1f} Hz, HIGH={base['high']:.1f} Hz, THRESHOLD={base['thr']:.1f} -> loss={base['loss']:.4f}")
    print(f"Optimal : LOW={best['low']:.1f} Hz, HIGH={best['high']:.1f} Hz, THRESHOLD={best['thr']:.1f} -> loss={best['loss']:.4f}\n")

    sos_base = signal.butter(ORDER, [base["low"], base["high"]], "bandpass", fs=FS, output="sos")
    sos_best = signal.butter(ORDER, [best["low"], best["high"]], "bandpass", fs=FS, output="sos")

    replays = {}
    print(f"{'Recording':<10} {'True WPM':>9} {'Base WPM':>9} {'Opt WPM':>9} {'True Keys':>10} {'Base Keys':>10} {'Opt Keys':>10} {'Opt Quiet FP':>13}")
    for speed in RECORDINGS:
        d = data[speed]
        y_b, c_b, w_b = replay_full(d["x"], sos_base, base["thr"])
        y_o, c_o, w_o = replay_full(d["x"], sos_best, best["thr"])
        replays[speed] = (y_b, c_b, w_b, y_o, c_o, w_o)

        wpm_b = float(np.mean(w_b[d["wpm_start"] : d["wpm_end"]]))
        wpm_o = float(np.mean(w_o[d["wpm_start"] : d["wpm_end"]]))
        idx_b = np.flatnonzero(c_b > 0)
        idx_o = np.flatnonzero(c_o > 0)
        keys_b = np.sum((idx_b >= d["type_start"]) & (idx_b <= d["type_end"])) / 2.0
        keys_o = np.sum((idx_o >= d["type_start"]) & (idx_o <= d["type_end"])) / 2.0
        qfp_o = int(np.sum((idx_o < d["type_start"]) | (idx_o > d["type_end"])))

        print(f"{speed:<10} {d['typed_wpm']:9.1f} {wpm_b:9.1f} {wpm_o:9.1f} {d['n_keys']:10d} {keys_b:10.1f} {keys_o:10.1f} {qfp_o:13d}")

    return base, best, replays


def plot_results(res, base, best, data, replays):
    """Generate 2 clean report figures: 1D parameter sensitivity and 4-speed WPM comparison."""
    vmax = float(np.percentile(res["loss"], 75))

    # --- Figure 1: 1D marginal sensitivity curves ---
    fig1, axes1 = plt.subplots(1, 3, figsize=(10.5, 3.6), sharey=True, layout="constrained")
    specs = [
        ("low", "Low cut-off (Hz)", LOW_RANGE),
        ("high", "High cut-off (Hz)", HIGH_RANGE),
        ("thr", "Threshold (ADC steps)", THR_RANGE),
    ]
    for ax, (key, xlabel, bounds) in zip(axes1, specs):
        ax.scatter(res[key], res["loss"], s=6, alpha=0.14, color="steelblue",
                   edgecolors="none", rasterized=True, label="Trials")
        bins = np.linspace(bounds[0], bounds[1], 18)
        centres, best_env = [], []
        for b0, b1 in zip(bins[:-1], bins[1:]):
            mask = (res[key] >= b0) & (res[key] < b1)
            if np.any(mask):
                centres.append(0.5 * (b0 + b1))
                best_env.append(float(np.min(res["loss"][mask])))
        ax.plot(centres, best_env, "k-o", markersize=3.5, linewidth=1.3, label="Best envelope")
        ax.axvline(base[key], color="tab:red", linestyle="--", linewidth=1.2, label="Initial")
        ax.axvline(best[key], color="tab:green", linestyle="-", linewidth=1.4, label="Optimised")
        ax.set_xlabel(xlabel)
        ax.set_ylim(0, min(vmax * 1.4, float(np.max(res["loss"]))))
    axes1[0].set_ylabel("Combined loss (lower is better)")
    axes1[0].legend(loc="upper right", fontsize=7.5)
    fig1.suptitle(f"Monte Carlo parameter sensitivity ({len(res)} trials)")

    # --- Figure 2: WPM replay across all 4 recordings (Initial vs Optimised) ---
    fig2, axes2 = plt.subplots(2, 2, figsize=(10.5, 6.2), sharey=True, layout="constrained")
    for idx, (ax, speed) in enumerate(zip(axes2.flat, RECORDINGS)):
        d = data[speed]
        _, _, w_b, _, _, w_o = replays[speed]
        t = np.arange(len(d["x"])) / d["fs"]
        ax.plot(t, w_b, "--", linewidth=1.1, alpha=0.85,
                label=f"Initial ({base['low']:.0f}-{base['high']:.0f} Hz, thr={base['thr']:.0f})")
        ax.plot(t, w_o, linewidth=1.4,
                label=f"Optimised ({best['low']:.0f}-{best['high']:.0f} Hz, thr={best['thr']:.0f})")
        ax.axhline(d["typed_wpm"], color="tab:red", linestyle=":", linewidth=1.2,
                   label="Key log WPM")
        ax.axvspan(d["wpm_start"] / d["fs"], d["wpm_end"] / d["fs"],
                   color="grey", alpha=0.12, label="Evaluation window")
        for limit, name in LEVELS:
            ax.axhline(limit, color="k", linestyle=":", linewidth=0.6, alpha=0.4)
            ax.text(0.02, limit + 1, name, va="bottom",
                    transform=ax.get_yaxis_transform(), fontsize=7, alpha=0.65)
        ax.set_title(f"{speed.capitalize()} (key log: {d['typed_wpm']:.0f} WPM)")
        if idx >= 2:
            ax.set_xlabel("Time (s)")
    axes2[0, 0].set_ylabel("Speed (WPM)")
    axes2[1, 0].set_ylabel("Speed (WPM)")
    axes2[0, 0].legend(loc="upper right", fontsize=7.5)
    fig2.suptitle("WPM replay: initial vs Monte Carlo optimised parameters")

    save_fig(fig1, "t1_opt_sensitivity")
    save_fig(fig2, "t1_opt_comparison")
    plt.show()


if __name__ == "__main__":
    data = load_all_recordings()
    res = run_monte_carlo(data)
    base, best, replays = print_summary(res, data)
    plot_results(res, base, best, data, replays)
