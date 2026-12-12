# Task 4 - keystroke detector and typing speed, one sample at a time through our IIR filters
# typing_monitor.py runs it in real time; run this file to replay the recordings through the same code

import numpy as np
import matplotlib.pyplot as plt
from iir_filter import IIRfilter
from filter_design import FS, LOW, HIGH, SOS, RECORDINGS, load


THRESHOLD = 20 # ADC steps: quiet stays below 5, click peaks have medians of 54 to 79 (good_test recordings)
HOLDOFF = int(0.04 * FS) # samples: one click lasts up to ~40 ms, a shorter hold-off counts it twice
RATE_FC = 0.2 # Hz: rate low-pass cut-off, time constant 1/(2 pi fc) = 0.8 s
LEVELS = [(80, "ultra"), (60, "fast"), (40, "normal"), (0, "slow")] # (lowest WPM, level)


# 1st order low-pass, own design (matched z-transform): s-plane pole -2 pi fc -> z = exp(-2 pi fc / fs), unity gain at DC
def lowpass(fc):
    a = np.exp(-2*np.pi*fc/FS)
    return [[1 - a, 0, 0, 1, -a, 0]] # one section with b2 = a2 = 0

def level(wpm):
    for limit, name in LEVELS:
        if wpm >= limit:
            return name


# --- DETECTOR ---
class TypingSpeed:
    def __init__(self, sos=SOS, threshold=THRESHOLD): # optimise.py tries other band-passes and thresholds
        self.bandpass = IIRfilter(sos)
        self.threshold = threshold
        self.rate = IIRfilter(lowpass(RATE_FC))
        self.holdoff = int(0.1 * FS) # ignore the band-pass start-up transient (the step to the DC level)
        self.wpm = 0.0

    # x: one sample in ADC steps; returns the band-passed sample and the click (0.5 keystrokes or 0)
    def process(self, x):
        y = self.bandpass.dofilter(x)

        click = 0.0
        if self.holdoff:
            self.holdoff -= 1
        elif abs(y) > self.threshold:
            click = 0.5 # each key clicks twice (down and up), so a click is half a keystroke
            self.holdoff = HOLDOFF

        self.wpm = self.rate.dofilter(click) * FS * 12 # keystrokes per second * 60 s / 5 keystrokes per word
        return y, click


# --- PLOTS ---
# plot a live run saved by typing_monitor.py (columns: raw, band-pass, click, WPM); used by reportCode.py too
def plot_run(out, name):
    t = np.arange(len(out)) / FS
    clicks = t[out[:, 2] > 0]
    fig, (ax_raw, ax_bp, ax_wpm) = plt.subplots(3, 1, sharex=True, figsize=(12, 8), layout="constrained")

    ax_raw.plot(t, out[:, 0], linewidth=0.5)
    ax_raw.set_title(f"{name}: raw")
    ax_raw.set_ylabel("ADC steps")

    marker_y = max(300, 1.05 * np.max(np.abs(out[:, 1]))) # click markers just above the largest peak
    ax_bp.plot(t, out[:, 1], linewidth=0.5)
    ax_bp.plot(clicks, np.full(len(clicks), marker_y), "kv", markersize=4, label="detected click")
    for limit in (THRESHOLD, -THRESHOLD):
        ax_bp.axhline(limit, color="k", linestyle=":")
    ax_bp.set_ylim(top=marker_y * 1.18)
    ax_bp.set_title(f"Band-pass {LOW}-{HIGH} Hz: {len(clicks)} clicks = {len(clicks) / 2:.1f} keystrokes detected")
    ax_bp.set_ylabel("ADC steps")
    ax_bp.legend(loc="upper right")

    ax_wpm.plot(t, out[:, 3])
    for limit, label in LEVELS:
        ax_wpm.axhline(limit, color="k", linestyle=":")
        ax_wpm.text(0.99, limit + 1, label, ha="right", va="bottom",
                    transform=ax_wpm.get_yaxis_transform(), fontsize=8, alpha=0.8)
    ax_wpm.set_title("Typing speed")
    ax_wpm.set_xlabel("Time (s)")
    ax_wpm.set_ylabel("Speed (WPM)")


# --- REPLAY THE RECORDINGS ---
if __name__ == "__main__":
    from saveSVGPDF import save_fig
    fig, axes = plt.subplots(len(RECORDINGS), 1, sharex=True, sharey=True, figsize=(12, 8), layout="constrained")
    fig_wpm, ax_wpm = plt.subplots(figsize=(12, 5), layout="constrained")

    for ax, speed in zip(axes, RECORDINGS):
        x, fs, keys = load(speed)
        monitor = TypingSpeed() # fresh state, as at program start
        out = []
        for v in x:
            y, click = monitor.process(v)
            out.append((y, click, monitor.wpm))
        out = np.array(out) # columns: band-pass, click, WPM
        t = np.arange(len(x)) / fs
        clicks = t[out[:, 1] > 0]
        typed = (len(keys) - 1) / (keys[-1] - keys[0]) * fs * 12 # WPM from the key log

        ax.plot(t, out[:, 0], linewidth=0.5, label="band-pass")
        ax.plot(clicks, np.full(len(clicks), 260), "kv", markersize=4, label="detected click")
        for k in keys:
            ax.axvline(k / fs, color="r", alpha=0.3) # logged key presses
        for limit in (THRESHOLD, -THRESHOLD):
            ax.axhline(limit, color="k", linestyle=":")
        ax.set_ylim(-260, 340)
        ax.set_title(f"{speed.capitalize()}: {len(keys)} keys logged, {len(clicks)} clicks = {len(clicks) / 2:.1f} keystrokes detected")

        ax_wpm.plot(t, out[:, 2], label=f"{speed} (key log: {typed:.0f} WPM)")
        print(f"{speed}: {len(keys)} keys, {len(clicks) / 2:.1f} detected, key log {typed:.0f} WPM, "
              f"monitor {np.mean(out[(keys[0] + keys[-1]) // 2 : keys[-1], 2]):.0f} WPM (mean over the 2nd half of the phrase)")

    axes[0].legend(loc="upper right")
    axes[-1].set_xlabel("Time (s)")
    fig.supylabel("Band-pass output (ADC steps)")

    for limit, name in LEVELS:
        ax_wpm.axhline(limit, color="k", linestyle=":")
        ax_wpm.text(0.01, limit + 1, name, va="bottom",
                    transform=ax_wpm.get_yaxis_transform(), fontsize=8, alpha=0.8)
    ax_wpm.set_title("Typing speed from the detected clicks (rate low-pass)")
    ax_wpm.set_xlabel("Time (s)")
    ax_wpm.set_ylabel("Speed (WPM, 5 keystrokes per word)")
    ax_wpm.legend()

    save_fig(fig, "t4_detection")
    save_fig(fig_wpm, "t4_wpm")
    plt.show()
