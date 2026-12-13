# Task 4 - real-time keystroke detector and typing speed (one sample at a time through our IIR filters)
# typing_monitor.py runs this live; run this file to replay the recordings through the same code

import test_iir # unit tests run first: a failing test stops the program here
import numpy as np
from iir_filter import IIRfilter
from filter_design import FS, LOW, HIGH, SOS, ENV_FC, ENV_SOS, RATE_SOS, RECORDINGS, load


# --- DETECTOR PARAMETERS ---
THRESHOLD = 11.4 # ADC steps: half the mean envelope click peak of the good_test recordings (22.71, filter_design.py)
STARTUP = int(0.15 * FS) # samples: ignore the start-up transient of the filters
WPM_SCALE = FS * 12 # keystrokes per sample -> WPM: x 60 s / 5 keystrokes per word
LEVELS = [(80, "ultra"), (60, "fast"), (40, "normal"), (0, "slow")] # (lowest WPM, level)


def level(wpm):
    for limit, name in LEVELS:
        if wpm >= limit:
            return name
    return "slow"


# --- DETECTOR ---
# band-pass -> |.| -> leaky integrator (envelope) -> static rising-edge threshold -> rate low-pass
class TypingSpeed:
    def __init__(self, threshold=THRESHOLD):
        self.bandpass = IIRfilter(SOS)
        self.envelope = IIRfilter(ENV_SOS)
        self.rate = IIRfilter(RATE_SOS)
        self.threshold = threshold
        self.above = False # True while envelope stays above threshold (one click per rising edge)
        self.startup = STARTUP
        self.wpm = 0.0

    # x: one sample in ADC steps; returns (band-pass, envelope, click)
    def process(self, x):
        y = self.bandpass.dofilter(x)
        env = self.envelope.dofilter(abs(y))

        click = 0.0
        if self.startup:
            self.startup -= 1
        elif env > self.threshold:
            if not self.above:
                click = 0.5 # our recordings give about two clicks per key (most likely down and up)
                self.above = True
        else:
            self.above = False

        self.wpm = self.rate.dofilter(click) * WPM_SCALE
        return y, env, click


# --- PLOTS ---
# plot a run (columns: raw, band-pass, envelope, click, WPM): live runs from typing_monitor.py, the replay in main.py
# typed: WPM from the key log (optional), drawn over the detected WPM
def plot_run(out, name, typed=None):
    import matplotlib.pyplot as plt
    t = np.arange(len(out)) / FS
    clicks = t[out[:, 3] > 0]
    fig, (ax_raw, ax_env, ax_wpm) = plt.subplots(3, 1, sharex=True, figsize=(12, 8), layout="constrained")

    ax_raw.plot(t, out[:, 0], linewidth=0.5)
    ax_raw.set_title(f"{name}: raw")
    ax_raw.set_ylabel("ADC steps")

    marker_y = 1.05 * np.max(out[:, 2]) # click markers just above the largest envelope peak
    ax_env.plot(t, np.abs(out[:, 1]), linewidth=0.4, alpha=0.3, label="|band-pass|")
    ax_env.plot(t, out[:, 2], linewidth=0.9, label=f"envelope ({ENV_FC:g} Hz)")
    ax_env.axhline(THRESHOLD, color="tab:red", linewidth=0.9, linestyle="--", label=f"static threshold ({THRESHOLD:g})")
    ax_env.plot(clicks, np.full(len(clicks), marker_y), "kv", markersize=4, label="detected click")
    ax_env.set_ylim(0, marker_y * 1.18)
    ax_env.set_title(f"Band-pass {LOW}-{HIGH} Hz + leaky envelope: {len(clicks)} clicks = {len(clicks) / 2:.1f} keystrokes detected")
    ax_env.set_ylabel("ADC steps")
    ax_env.legend(loc="upper right")

    ax_wpm.plot(t, out[:, 4], label="detected")
    if typed is not None:
        ax_wpm.plot(t, typed, "--", label="typed (key log, same rate low-pass)")
        ax_wpm.legend(loc="upper left")
    for limit, tier in LEVELS:
        ax_wpm.axhline(limit, color="k", linestyle=":")
        ax_wpm.text(0.99, limit + 1, tier, ha="right", va="bottom",
                    transform=ax_wpm.get_yaxis_transform(), fontsize=8, alpha=0.8)
    ax_wpm.set_title("Typing speed")
    ax_wpm.set_xlabel("Time (s)")
    ax_wpm.set_ylabel("Speed (WPM)")


# --- REPLAY THE RECORDINGS ---
if __name__ == "__main__":
    import matplotlib.pyplot as plt
    from saveSVGPDF import save_fig # TODO (PRE-SUBMISSION): strip saveSVGPDF import/calls and remove saveSVGPDF.py
    fig, axes = plt.subplots(len(RECORDINGS), 1, sharex=True, sharey=True, figsize=(12, 8), layout="constrained")
    fig_wpm, ax_wpm = plt.subplots(figsize=(12, 5), layout="constrained")

    for ax, speed in zip(axes, RECORDINGS):
        x, fs, keys = load(f"good_test_{speed}")
        monitor = TypingSpeed() # fresh state, as at program start
        out = np.array([(*monitor.process(v), monitor.wpm) for v in x.tolist()]) # bp, env, click, WPM
        t = np.arange(len(x)) / fs
        clicks = t[out[:, 2] > 0]
        typed = (len(keys) - 1) / (keys[-1] - keys[0]) * fs * 12 # WPM from the key log

        ax.plot(t, np.abs(out[:, 0]), linewidth=0.4, alpha=0.25, label="|band-pass|")
        ax.plot(t, out[:, 1], linewidth=0.9, label=f"envelope ({ENV_FC:g} Hz)")
        ax.axhline(THRESHOLD, color="tab:red", linewidth=0.8, linestyle="--", label=f"static threshold ({THRESHOLD:g})")
        ax.plot(clicks, np.full(len(clicks), 90), "kv", markersize=3.5, label="detected click")
        for k in keys:
            ax.axvline(k / fs, color="r", alpha=0.2) # logged key presses
        ax.set_ylim(0, 100)
        ax.set_title(f"{speed.capitalize()}: {len(keys)} keys logged, {len(clicks)} clicks = {len(clicks) / 2:.1f} keystrokes detected")

        ax_wpm.plot(t, out[:, 3], label=f"{speed} (key log: {typed:.0f} WPM)")
        quiet_max = np.max(out[STARTUP : keys[0] - int(0.5 * fs), 1])
        print(f"{speed}: {len(keys)} keys, {len(clicks) / 2:.1f} detected, quiet env max {quiet_max:.2f}, "
              f"key log {typed:.1f} WPM, monitor {np.mean(out[(keys[0] + keys[-1]) // 2 : keys[-1], 3]):.1f} WPM")

    axes[0].legend(loc="upper right", ncol=2)
    axes[-1].set_xlabel("Time (s)")
    fig.supylabel("Amplitude (ADC steps)")

    for limit, tier in LEVELS:
        ax_wpm.axhline(limit, color="k", linestyle=":")
        ax_wpm.text(0.01, limit + 1, tier, va="bottom",
                    transform=ax_wpm.get_yaxis_transform(), fontsize=8, alpha=0.8)
    ax_wpm.set_title("Typing speed from detected clicks (rate low-pass)")
    ax_wpm.set_xlabel("Time (s)")
    ax_wpm.set_ylabel("Speed (WPM, 5 keystrokes per word)")
    ax_wpm.legend()

    save_fig(fig, "t4_detection")
    save_fig(fig_wpm, "t4_wpm")
    plt.show()

