# Task 4 - real-time keystroke detector and typing speed (one sample at a time through our IIR filters)
# typing_monitor.py runs this live; run this file to replay the recordings through the same code

import numpy as np
import matplotlib.pyplot as plt
from iir_filter import IIRfilter
from filter_design import FS, LOW, HIGH, SOS, ENV_FC, ENV_SOS, RATE_SOS, RECORDINGS, load


# --- DETECTOR PARAMETERS ---
THRESHOLD = 5.0          # ADC steps: floor the threshold decays to (quiet envelope < 1; at 4 key rebounds count as clicks)
DECAY_TAU = 0.01         # s: exponential decay time constant from each peak back to THRESHOLD
DROP = 0.55              # fraction of peak below which peak tracking ends and decay starts
STARTUP = int(0.15 * FS) # samples: ignore filter start-up transient

DECAY = float(np.exp(-1.0 / (DECAY_TAU * FS))) # per-sample decay factor
WPM_SCALE = float(FS * 12)                     # keystrokes/sample -> WPM (60 s / 5 keys per word)
LEVELS = [(80, "ultra"), (60, "fast"), (40, "normal"), (0, "slow")] # (lowest WPM, level)


def level(wpm):
    for limit, name in LEVELS:
        if wpm >= limit:
            return name


# --- DETECTOR ---
# band-pass -> |.| -> leaky integrator (envelope) -> dynamic threshold -> rate low-pass
class TypingSpeed:
    def __init__(self):
        self.bandpass = IIRfilter(SOS)
        self.envelope = IIRfilter(ENV_SOS)
        self.rate = IIRfilter(RATE_SOS)
        self.threshold = THRESHOLD
        self.tracking = False # True while riding a click up to its peak
        self.startup = STARTUP
        self.wpm = 0.0

    # x: one sample in ADC steps; returns (band-pass, envelope, dynamic threshold, click)
    def process(self, x):
        y = self.bandpass.dofilter(x)
        env = self.envelope.dofilter(abs(y))

        click = 0.0
        if self.startup:
            self.startup -= 1
        elif self.tracking:
            if env > self.threshold:
                self.threshold = env # ride up to the peak
            elif env < DROP * self.threshold:
                self.tracking = False # past peak: start exponential decay
        else:
            self.threshold = THRESHOLD + (self.threshold - THRESHOLD) * DECAY
            if env > self.threshold:
                click = 0.5 # each key clicks twice (down and up)
                self.threshold = env
                self.tracking = True

        self.wpm = self.rate.dofilter(click) * WPM_SCALE
        return y, env, self.threshold, click


# --- PLOTS ---
# Plot a live run saved by typing_monitor.py (columns: raw, band-pass, envelope, threshold, click, WPM)
def plot_run(out, name):
    t = np.arange(len(out)) / FS
    clicks = t[out[:, 4] > 0]
    fig, (ax_raw, ax_env, ax_wpm) = plt.subplots(3, 1, sharex=True, figsize=(12, 8), layout="constrained")

    ax_raw.plot(t, out[:, 0], linewidth=0.5)
    ax_raw.set_title(f"{name}: raw")
    ax_raw.set_ylabel("ADC steps")

    marker_y = max(120, 1.05 * np.max(out[:, 2])) # click markers just above the largest envelope peak
    ax_env.plot(t, np.abs(out[:, 1]), linewidth=0.4, alpha=0.3, label="|band-pass|")
    ax_env.plot(t, out[:, 2], linewidth=0.9, label=f"envelope ({ENV_FC:g} Hz)")
    ax_env.plot(t, out[:, 3], color="tab:red", linewidth=0.9, linestyle="--", label="dynamic threshold")
    ax_env.plot(clicks, np.full(len(clicks), marker_y), "kv", markersize=4, label="detected click")
    ax_env.axhline(THRESHOLD, color="k", linestyle=":", alpha=0.6, label=f"floor ({THRESHOLD:g})")
    ax_env.set_ylim(0, marker_y * 1.18)
    ax_env.set_title(f"Band-pass {LOW}-{HIGH} Hz + leaky envelope: {len(clicks)} clicks = {len(clicks) / 2:.1f} keystrokes detected")
    ax_env.set_ylabel("ADC steps")
    ax_env.legend(loc="upper right")

    ax_wpm.plot(t, out[:, 5])
    for limit, name_tier in LEVELS:
        ax_wpm.axhline(limit, color="k", linestyle=":")
        ax_wpm.text(0.99, limit + 1, name_tier, ha="right", va="bottom",
                    transform=ax_wpm.get_yaxis_transform(), fontsize=8, alpha=0.8)
    ax_wpm.set_title("Typing speed")
    ax_wpm.set_xlabel("Time (s)")
    ax_wpm.set_ylabel("Speed (WPM)")


# --- REPLAY THE RECORDINGS ---
if __name__ == "__main__":
    from saveSVGPDF import save_fig # TODO (PRE-SUBMISSION): strip saveSVGPDF import/calls and remove saveSVGPDF.py
    fig, axes = plt.subplots(len(RECORDINGS), 1, sharex=True, sharey=True, figsize=(12, 8), layout="constrained")
    fig_wpm, ax_wpm = plt.subplots(figsize=(12, 5), layout="constrained")

    for ax, speed in zip(axes, RECORDINGS):
        x, fs, keys = load(speed)
        monitor = TypingSpeed() # fresh state, as at program start
        out = np.array([(*monitor.process(v), monitor.wpm) for v in x.tolist()]) # bp, env, thr, click, WPM
        t = np.arange(len(x)) / fs
        clicks = t[out[:, 3] > 0]
        typed = (len(keys) - 1) / (keys[-1] - keys[0]) * fs * 12 # WPM from the key log

        ax.plot(t, np.abs(out[:, 0]), linewidth=0.4, alpha=0.25, label="|band-pass|")
        ax.plot(t, out[:, 1], linewidth=0.9, label=f"envelope ({ENV_FC:g} Hz)")
        ax.plot(t, out[:, 2], color="tab:red", linewidth=0.8, linestyle="--", label="dynamic threshold")
        ax.plot(clicks, np.full(len(clicks), 130), "kv", markersize=3.5, label="detected click")
        for k in keys:
            ax.axvline(k / fs, color="r", alpha=0.2) # logged key presses
        ax.axhline(THRESHOLD, color="k", linestyle=":", alpha=0.6)
        ax.set_ylim(0, 150)
        ax.set_title(f"{speed.capitalize()}: {len(keys)} keys logged, {len(clicks)} clicks = {len(clicks) / 2:.1f} keystrokes detected")

        ax_wpm.plot(t, out[:, 4], label=f"{speed} (key log: {typed:.0f} WPM)")
        quiet_max = np.max(out[STARTUP : keys[0] - int(0.5 * fs), 1])
        print(f"{speed}: {len(keys)} keys, {len(clicks) / 2:.1f} detected, quiet env max {quiet_max:.2f}, "
              f"key log {typed:.1f} WPM, monitor {np.mean(out[(keys[0] + keys[-1]) // 2 : keys[-1], 4]):.1f} WPM")

    axes[0].legend(loc="upper right", ncol=2)
    axes[-1].set_xlabel("Time (s)")
    fig.supylabel("Amplitude (ADC steps)")

    for limit, name_tier in LEVELS:
        ax_wpm.axhline(limit, color="k", linestyle=":")
        ax_wpm.text(0.01, limit + 1, name_tier, va="bottom",
                    transform=ax_wpm.get_yaxis_transform(), fontsize=8, alpha=0.8)
    ax_wpm.set_title("Typing speed from detected clicks (rate low-pass)")
    ax_wpm.set_xlabel("Time (s)")
    ax_wpm.set_ylabel("Speed (WPM, 5 keystrokes per word)")
    ax_wpm.legend()

    save_fig(fig, "t4_detection")
    save_fig(fig_wpm, "t4_wpm")
    plt.show()

