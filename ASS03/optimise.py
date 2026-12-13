# DO NOT SUBMIT: offline parameter sweep only — exclude optimise.py from the submission zip!
# (Bernd feedback: "code optimisation, not filter design"; tune cut-offs from spectra/measurements)
# Stage 1 sweeps (LOW, HIGH, ENV_FC) on click detection; Stage 2 sweeps RATE_FC on WPM tracking

from pathlib import Path
import numpy as np
import matplotlib.pyplot as plt
from scipy import signal
from iir_filter import IIRfilter
from filter_design import FS, LOW, HIGH, ENV_FC, RATE_FC, lowpass
from typing_speed import TypingSpeed, THRESHOLD, DECAY, DROP, STARTUP, WPM_SCALE, LEVELS, level


# --- SWEEP RANGES ---
LOW_GRID = np.arange(40, 281, 30, dtype=float)                            # Hz: band-pass lower edge
HIGH_GRID = np.arange(160, 481, 40, dtype=float)                          # Hz: band-pass upper edge (< Nyquist)
MIN_BW = 60.0                                                             # Hz: minimum passband width
ENV_GRID = np.array([2, 4, 6, 8, 10, 12, 16, 20, 30, 45, 65], dtype=float) # Hz: leaky envelope LPF
RATE_GRID = np.geomspace(0.05, 2.0, 25)                                   # Hz: rate LPF (log-spaced)


# --- LOAD RECORDINGS ---
# Load every valid .tsv recording in recordings_dir regardless of filename
def load_recordings(recordings_dir):
    recs = []
    for path in sorted(Path(recordings_dir).glob("*.tsv")):
        with open(path) as f:
            header = [line[2:] for line in f if line.startswith("#")]
        fs = float(header[0].split()[2])
        keys = np.array([int(line.split("\t")[0]) for line in header[2:]], dtype=int)
        if len(keys) < 2:
            print(f"Skipping {path.name}: fewer than 2 logged keys")
            continue

        x = np.loadtxt(path)
        x[(x > 1) | (np.round(x * 1023) == 512)] = np.median(x) # drop serial glitches
        typed = float((len(keys) - 1) / (keys[-1] - keys[0]) * fs * 12) # key-log WPM
        typing = (max(STARTUP, int(keys[0] - 0.5 * fs)), min(len(x), int(keys[-1] + 0.5 * fs)))
        wpm_win = (int((keys[0] + keys[-1]) // 2), int(keys[-1])) # steady-state second half of phrase
        recs.append({"name": path.stem, "x": (x * 1023).tolist(), "fs": fs,
                     "n_keys": len(keys), "typed": typed, "typing": typing, "wpm_win": wpm_win})
    if not recs:
        raise FileNotFoundError(f"No valid .tsv recordings found in {recordings_dir}")
    return recs


# --- SIGNAL CHAIN & LOSS ---
# Filter x one sample at a time through our IIR class, identical to real time
def filter_signal(sos, x):
    chain = IIRfilter(sos)
    return [chain.dofilter(v) for v in x]

# Dynamic-threshold click detector matching TypingSpeed.process (returns 0.5 per click)
def detect_clicks(env):
    clicks = [0.0] * len(env)
    thr, tracking = THRESHOLD, False
    for i in range(STARTUP, len(env)):
        e = env[i]
        if tracking:
            if e > thr:
                thr = e
            elif e < DROP * thr:
                tracking = False
        else:
            thr = THRESHOLD + (thr - THRESHOLD) * DECAY
            if e > thr:
                clicks[i] = 0.5
                thr = e
                tracking = True
    return clicks

# Detection loss: relative keystroke count error + 0.25 per quiet false click, averaged over recordings
def score_detection(click_streams, recs):
    loss, false_total = 0.0, 0
    for clicks, rec in zip(click_streams, recs):
        t0, t1 = rec["typing"]
        inside = sum(clicks[t0:t1])
        false = round((sum(clicks[:t0]) + sum(clicks[t1:])) * 2)
        loss += abs(inside - rec["n_keys"]) / rec["n_keys"] + 0.25 * false
        false_total += false
    return loss / len(recs), false_total

# Rate loss: relative RMS error of WPM against key-log WPM (penalises both lag and click ripple)
def score_rate(click_streams, recs, rate_fc):
    sos = lowpass(rate_fc)
    loss, tiers = 0.0, 0
    for clicks, rec in zip(click_streams, recs):
        w0, w1 = rec["wpm_win"]
        wpm = np.array(filter_signal(sos, clicks)) * WPM_SCALE
        loss += np.sqrt(np.mean((wpm[w0:w1] - rec["typed"]) ** 2)) / rec["typed"]
        tiers += level(float(np.mean(wpm[w0:w1]))) == level(rec["typed"])
    return float(loss / len(recs)), tiers

# Run the real-time TypingSpeed class with custom filter cut-offs for final verification and plotting
def replay(rec, low, high, env_fc, rate_fc):
    monitor = TypingSpeed()
    monitor.bandpass = IIRfilter(signal.butter(4, [low, high], "bandpass", fs=FS, output="sos"))
    monitor.envelope = IIRfilter(lowpass(env_fc))
    monitor.rate = IIRfilter(lowpass(rate_fc))
    return np.array([(*monitor.process(v), monitor.wpm) for v in rec["x"]])


# --- SWEEPS ---
# Stage 1: wide grid sweep over (LOW, HIGH, ENV_FC); reuses |band-pass| across all ENV_FC values
def sweep_detection(recs):
    rows, best_loss, best_clicks = [], np.inf, None
    for low in LOW_GRID:
        for high in HIGH_GRID:
            if high - low < MIN_BW:
                continue
            sos = signal.butter(4, [low, high], "bandpass", fs=FS, output="sos")
            abs_ys = [[abs(v) for v in filter_signal(sos, rec["x"])] for rec in recs]
            for env_fc in ENV_GRID:
                env_sos = lowpass(env_fc)
                clicks = [detect_clicks(filter_signal(env_sos, ay)) for ay in abs_ys]
                loss, false = score_detection(clicks, recs)
                rows.append((low, high, env_fc, loss, false))
                if loss < best_loss:
                    best_loss, best_clicks = loss, clicks
    return np.array(rows), best_clicks

# Stage 2: wide log-spaced sweep over RATE_FC on the optimal click streams
def sweep_rate(click_streams, recs):
    rows = [(fc, *score_rate(click_streams, recs, fc)) for fc in RATE_GRID]
    return np.array(rows)


# --- MAIN ---
if __name__ == "__main__":
    RECORDINGS_DIR = Path(__file__).resolve().parent / "data" / "recordings" # folder of .tsv recordings
    from saveSVGPDF import save_fig # TODO (PRE-SUBMISSION): optimise.py + saveSVGPDF.py are not submitted

    recs = load_recordings(RECORDINGS_DIR)
    print(f"Loaded {len(recs)} recordings from {RECORDINGS_DIR}: {[r['name'] for r in recs]}")

    # Baseline with the current filter_design.py values
    sos0 = signal.butter(4, [LOW, HIGH], "bandpass", fs=FS, output="sos")
    clicks0 = [detect_clicks(filter_signal(lowpass(ENV_FC), [abs(v) for v in filter_signal(sos0, r["x"])]))
               for r in recs]
    det0, false0 = score_detection(clicks0, recs)
    rate0, tiers0 = score_rate(clicks0, recs, RATE_FC)

    # Wide sweeps across all four filter variables
    det_data, best_clicks = sweep_detection(recs)
    best_det = det_data[np.argmin(det_data[:, 3])]
    best_low, best_high, best_env, det1, false1 = best_det

    rate_data = sweep_rate(best_clicks, recs)
    best_rate, rate1, tiers1 = rate_data[np.argmin(rate_data[:, 1])]

    print(f"\nCurrent   : LOW={LOW:g}, HIGH={HIGH:g}, ENV_FC={ENV_FC:g}, RATE_FC={RATE_FC:g} | "
          f"det loss {det0:.4f} ({false0} false), rate RMSE {rate0:.4f} ({tiers0}/{len(recs)} tiers)")
    print(f"Optimised : LOW={best_low:g}, HIGH={best_high:g}, ENV_FC={best_env:g}, RATE_FC={best_rate:.3f} | "
          f"det loss {det1:.4f} ({false1:.0f} false), rate RMSE {rate1:.4f} ({tiers1:.0f}/{len(recs)} tiers)")
    print(f"\nfilter_design.py values:\n"
          f"  LOW, HIGH = {best_low:.0f}, {best_high:.0f}\n"
          f"  ENV_FC = {best_env:g}\n"
          f"  RATE_FC = {best_rate:.2f}\n")

    # Plot 1: marginal loss sensitivity across all four filter variables
    fig_sens, axes = plt.subplots(1, 4, figsize=(12, 3.3), layout="constrained")
    ylim = min(1.0, float(np.percentile(det_data[:, 3], 75)))
    specs = [(0, LOW, best_low, "LOW (Hz)", None),
             (1, HIGH, best_high, "HIGH (Hz)", None),
             (2, ENV_FC, best_env, "ENV_FC (Hz)", [2, 5, 10, 20, 50])]
    for ax, (col, cur, opt, label, log_ticks) in zip(axes[:3], specs):
        vals = np.unique(det_data[:, col])
        min_loss = [np.min(det_data[det_data[:, col] == v, 3]) for v in vals]
        ax.scatter(det_data[:, col], det_data[:, 3], s=8, alpha=0.15, edgecolors="none", label="All trials")
        ax.plot(vals, min_loss, "k-o", markersize=3.5, label="Min loss")
        ax.axvline(cur, color="tab:red", linestyle="--", label="Current")
        ax.axvline(opt, color="tab:green", label="Optimised")
        if log_ticks:
            ax.set_xscale("log")
            ax.set_xticks(log_ticks, [str(t) for t in log_ticks])
            ax.xaxis.set_minor_formatter(plt.NullFormatter())
        ax.set_xlabel(label)
        ax.set_ylim(0, ylim)
    for ax in axes[1:3]:
        ax.tick_params(labelleft=False)
    axes[0].set_ylabel("Detection loss")
    axes[0].legend(loc="upper right", fontsize=7)

    axes[3].plot(rate_data[:, 0], rate_data[:, 1], "k-o", markersize=3.5, label="WPM RMSE")
    axes[3].axvline(RATE_FC, color="tab:red", linestyle="--", label="Current")
    axes[3].axvline(best_rate, color="tab:green", label="Optimised")
    axes[3].set_xscale("log")
    rate_ticks = [0.05, 0.2, 0.5, 2]
    axes[3].set_xticks(rate_ticks, [str(t) for t in rate_ticks])
    axes[3].xaxis.set_minor_formatter(plt.NullFormatter())
    axes[3].set_xlabel("RATE_FC (Hz)")
    axes[3].set_ylabel("Relative WPM RMSE")
    axes[3].legend(loc="upper left", fontsize=7)
    fig_sens.suptitle(f"Filter parameter sweeps ({len(det_data)} detection + {len(rate_data)} rate trials)")

    # Plot 2: WPM replay (current vs optimised) through the real-time TypingSpeed class
    ncols = min(2, len(recs))
    nrows = int(np.ceil(len(recs) / ncols))
    fig_comp, axes2 = plt.subplots(nrows, ncols, figsize=(5.5 * ncols, 3.2 * nrows),
                                   sharey=True, layout="constrained", squeeze=False)
    for ax, rec in zip(axes2.flat, recs):
        t = np.arange(len(rec["x"])) / rec["fs"]
        w0, w1 = rec["wpm_win"]
        for params, style, tag in (((LOW, HIGH, ENV_FC, RATE_FC), "--", "Current"),
                                   ((best_low, best_high, best_env, best_rate), "-", "Optimised")):
            out = replay(rec, *params)
            ax.plot(t, out[:, 4], style, label=tag)
            print(f"{rec['name']:18s} {tag:9s}: {np.sum(out[:, 3]):4.1f}/{rec['n_keys']} keys, "
                  f"mean {np.mean(out[w0:w1, 4]):5.1f} WPM (key log {rec['typed']:.1f})")
        ax.axhline(rec["typed"], color="tab:red", linestyle=":", label="Key log WPM")
        ax.axvspan(w0 / rec["fs"], w1 / rec["fs"], color="grey", alpha=0.12, label="Eval window")
        for limit, tier in LEVELS:
            ax.axhline(limit, color="k", linestyle=":", linewidth=0.6, alpha=0.4)
            ax.text(0.98, limit + 1, tier, ha="right", va="bottom",
                    transform=ax.get_yaxis_transform(), fontsize=7, alpha=0.65)
        ax.set_title(f"{rec['name']} ({rec['n_keys']} keys, {rec['typed']:.0f} WPM)")
    for ax in axes2.flat[len(recs):]:
        ax.set_visible(False)
    for ax in axes2[-1]:
        ax.set_xlabel("Time (s)")
    for ax in axes2[:, 0]:
        ax.set_ylabel("Speed (WPM)")
    axes2[0, 0].legend(loc="upper left", fontsize=7.5)
    fig_comp.suptitle("WPM replay: current vs optimised filter parameters")

    save_fig(fig_sens, "t1_opt_sensitivity")
    save_fig(fig_comp, "t1_opt_comparison")
    plt.show()
