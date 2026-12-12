# Task 4 - dynamic-threshold keystroke detector and typing speed, one sample at a time through our IIR filters
# typing_monitor.py runs it in real time; run this file to replay the recordings through the same code

from pathlib import Path
import sys
import numpy as np
import matplotlib.pyplot as plt

sys.path.append(str(Path(__file__).resolve().parent.parent)) # import iir_filter and filter_design from ASS03
from iir_filter import IIRfilter
from filter_design import FS, LOW, HIGH, SOS, RECORDINGS, load


# dynamic threshold detector settings, chosen by optimise.py
ENV_FC = 11.5 # Hz: 1st-order IIR leaky integrator on |band-pass|, time constant 1/(2 pi fc) = 13.8 ms
FLOOR = 3.72 # ADC steps: idle floor above quiet envelope noise and light pre-typing hand contact
DECAY_TAU = 0.0099 # s: exponential drop time constant (~10 ms) from each detected peak back toward the baseline
DROP = 0.55 # fraction of the peak below which peak tracking ends and the exponential drop begins
BASE_SCALE = 0.04 # gentle adaptive baseline: fraction of slow activity added to FLOOR while typing
BASE_TAU = 0.6 # s: slow leaky decay of typing activity back to 0 when idle (baseline returns to FLOOR)
STARTUP = int(0.15 * FS) # samples: ignore the band-pass DC step transient (< 0.1 ADC steps by 150 ms)

RATE_FC = 0.2 # Hz: rate low-pass cut-off, time constant 1/(2 pi fc) = 0.8 s
LEVELS = [(80, "ultra"), (60, "fast"), (40, "normal"), (0, "slow")] # (lowest WPM, level)


# 1st order low-pass, own design (matched z-transform): s-plane pole -2 pi fc -> z = exp(-2 pi fc / fs), unity gain at DC
def lowpass(fc):
    a = np.exp(-2 * np.pi * fc / FS)
    return [[1 - a, 0, 0, 1, -a, 0]] # one section with b2 = a2 = 0


def level(wpm):
    for limit, name in LEVELS:
        if wpm >= limit:
            return name


# --- DETECTOR ---
# band-pass -> |.| -> 1st-order IIR leaky envelope -> peak-following dynamic threshold -> rate low-pass
class TypingSpeed:
    def __init__(self, env_fc=ENV_FC, floor=FLOOR, decay_tau=DECAY_TAU,
                 drop=DROP, base_scale=BASE_SCALE, base_tau=BASE_TAU): # optimise.py tries other settings
        self.bandpass = IIRfilter(SOS)
        self.envelope = IIRfilter(lowpass(env_fc))
        self.rate = IIRfilter(lowpass(RATE_FC))
        self.floor = float(floor)
        self.decay = float(np.exp(-1.0 / (decay_tau * FS)))
        self.drop = float(drop)
        self.base_scale = float(base_scale)
        self.base_decay = float(np.exp(-1.0 / (base_tau * FS)))
        self.startup = STARTUP
        self.threshold = self.floor
        self.activity = 0.0 # slow leaky peak of the envelope (0 in silence -> baseline sits at FLOOR)
        self.tracking = False # True while riding a click up to its peak
        self.wpm = 0.0

    # x: one sample in ADC steps; returns (band-pass, envelope, dynamic threshold, click)
    def process(self, x):
        y = self.bandpass.dofilter(x)
        env = self.envelope.dofilter(abs(y))

        click = 0.0
        if self.startup:
            self.startup -= 1
            return y, env, self.threshold, click

        # slow activity tracker: rests at 0 in quiet, floats the baseline gently above finger touches while typing
        s = self.activity * self.base_decay
        self.activity = env if env > s else s

        if self.tracking:
            if env > self.threshold:
                self.threshold = env # move up to the peak detected
            elif env < self.drop * self.threshold:
                self.tracking = False # past the peak: start exponential drop
        else:
            base = self.floor + self.base_scale * self.activity
            self.threshold = base + (self.threshold - base) * self.decay # exponential drop back to baseline
            if env > self.threshold:
                click = 0.5 # each key clicks twice (down and up), so a click is half a keystroke
                self.threshold = env
                self.tracking = True

        self.wpm = self.rate.dofilter(click) * FS * 12 # keystrokes per second * 60 s / 5 keystrokes per word
        return y, env, self.threshold, click


# --- PLOTS ---
# plot a live run saved by typing_monitor.py
# supports both 6 columns (raw, band-pass, envelope, threshold, click, WPM) and legacy 5-column runs
def plot_run(out, name):
    t = np.arange(len(out)) / FS
    has_thr = out.shape[1] >= 6
    click_col, wpm_col = (4, 5) if has_thr else (3, 4)
    clicks = t[out[:, click_col] > 0]
    fig, (ax_raw, ax_bp, ax_wpm) = plt.subplots(3, 1, sharex=True, figsize=(12, 8), layout="constrained")

    ax_raw.plot(t, out[:, 0], linewidth=0.5)
    ax_raw.set_title(f"{name}: raw")
    ax_raw.set_ylabel("ADC steps")

    marker_y = max(120, 1.05 * np.max(out[:, 2])) # click markers just above the largest envelope peak
    ax_bp.plot(t, np.abs(out[:, 1]), linewidth=0.4, alpha=0.3, label="|band-pass|")
    ax_bp.plot(t, out[:, 2], linewidth=0.9, label="envelope")
    if has_thr:
        ax_bp.plot(t, out[:, 3], color="tab:red", linewidth=0.9, linestyle="--", label="dynamic threshold")
    ax_bp.plot(clicks, np.full(len(clicks), marker_y), "kv", markersize=4, label="detected click")
    ax_bp.axhline(FLOOR, color="k", linestyle=":", alpha=0.6, label=f"idle floor ({FLOOR:g})")
    ax_bp.set_ylim(0, marker_y * 1.18)
    ax_bp.set_title(f"Band-pass {LOW}-{HIGH} Hz + leaky envelope: {len(clicks)} clicks = {len(clicks) / 2:.1f} keystrokes detected")
    ax_bp.set_ylabel("ADC steps")
    ax_bp.legend(loc="upper right")

    ax_wpm.plot(t, out[:, wpm_col])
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
    fig_zoom, ax_zoom = plt.subplots(figsize=(12, 4), layout="constrained")
    fig_wpm, ax_wpm = plt.subplots(figsize=(12, 5), layout="constrained")

    for ax, speed in zip(axes, RECORDINGS):
        x, fs, keys = load(speed)
        monitor = TypingSpeed() # fresh state, as at program start
        out = np.array([(*monitor.process(v), monitor.wpm) for v in x]) # band-pass, env, thr, click, WPM
        t = np.arange(len(x)) / fs
        clicks = t[out[:, 3] > 0]
        typed = (len(keys) - 1) / (keys[-1] - keys[0]) * fs * 12 # WPM from the key log

        ax.plot(t, np.abs(out[:, 0]), linewidth=0.4, alpha=0.25, label="|band-pass|")
        ax.plot(t, out[:, 1], linewidth=0.9, label=f"envelope ({ENV_FC} Hz LPF)")
        ax.plot(t, out[:, 2], color="tab:red", linewidth=0.8, linestyle="--", label="dynamic threshold")
        ax.plot(clicks, np.full(len(clicks), 130), "kv", markersize=3.5, label="detected click")
        for k in keys:
            ax.axvline(k / fs, color="r", alpha=0.2) # logged key presses
        ax.axhline(FLOOR, color="k", linestyle=":", alpha=0.6)
        ax.set_ylim(0, 150)
        ax.set_title(f"{speed.capitalize()}: {len(keys)} keys logged, {len(clicks)} clicks = {len(clicks) / 2:.1f} keystrokes detected")

        if speed == "slow":
            m = (t >= 6.0) & (t <= 8.5) # zoom onto several keystrokes to show peak tracking and exponential drop
            ax_zoom.plot(t[m], np.abs(out[m, 0]), linewidth=0.5, alpha=0.25, label="|band-pass|")
            ax_zoom.plot(t[m], out[m, 1], linewidth=1.3, label=f"envelope ({ENV_FC} Hz LPF)")
            ax_zoom.plot(t[m], out[m, 2], color="tab:red", linewidth=1.2, linestyle="--", label="dynamic threshold")
            c_idx = np.flatnonzero(out[:, 3] > 0)
            c_zoom = c_idx[(t[c_idx] >= 6.0) & (t[c_idx] <= 8.5)]
            ax_zoom.plot(t[c_zoom], out[c_zoom, 1], "kv", markersize=5, label="detected click")
            for k in keys:
                if 6.0 <= k / fs <= 8.5:
                    ax_zoom.axvline(k / fs, color="r", alpha=0.25)
            ax_zoom.axhline(FLOOR, color="k", linestyle=":", alpha=0.6, label=f"idle floor ({FLOOR:g})")
            ax_zoom.set_ylim(0, 130)
            ax_zoom.set_title("Zoomed view (slow, 6.0-8.5 s): dynamic threshold riding peaks and decaying over secondary bumps")
            ax_zoom.set_xlabel("Time (s)")
            ax_zoom.set_ylabel("Amplitude (ADC steps)")
            ax_zoom.legend(loc="upper right")

        ax_wpm.plot(t, out[:, 4], label=f"{speed} (key log: {typed:.0f} WPM)")
        quiet_max = np.max(out[STARTUP : keys[0] - int(0.5 * fs), 1])
        print(f"{speed}: {len(keys)} keys, {len(clicks) / 2:.1f} detected, quiet env max {quiet_max:.2f}, "
              f"key log {typed:.1f} WPM, monitor {np.mean(out[(keys[0] + keys[-1]) // 2 : keys[-1], 4]):.1f} WPM")

    axes[0].legend(loc="upper right", ncol=2)
    axes[-1].set_xlabel("Time (s)")
    fig.supylabel("Amplitude (ADC steps)")

    for limit, name in LEVELS:
        ax_wpm.axhline(limit, color="k", linestyle=":")
        ax_wpm.text(0.01, limit + 1, name, va="bottom",
                    transform=ax_wpm.get_yaxis_transform(), fontsize=8, alpha=0.8)
    ax_wpm.set_title("Typing speed from the dynamic-threshold detector (rate low-pass)")
    ax_wpm.set_xlabel("Time (s)")
    ax_wpm.set_ylabel("Speed (WPM, 5 keystrokes per word)")
    ax_wpm.legend()

    save_fig(fig, "leaky_detection")
    save_fig(fig_zoom, "leaky_zoom")
    save_fig(fig_wpm, "leaky_wpm")
    plt.show()
