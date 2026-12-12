# Task 4 - keystroke detector and typing speed, one sample at a time through our IIR filters
# typing_monitor.py runs it in real time; run this file to replay the recordings through the same code

import numpy as np
import matplotlib.pyplot as plt
from iir_filter import IIRfilter
from filter_design import FS, LOW, HIGH, SOS, RECORDINGS, load


# click detector settings, chosen by optimise.py
ENV_FC = 15 # Hz: envelope low-pass (leaky integrator) of |band-pass|, time constant 1/(2 pi fc) = 10.6 ms
TRIGGER = 15.9 # ADC steps: a click starts when the envelope rises above this (quiet envelope stays below 3.1)
REARM = 4.9 # ADC steps: the next click needs the envelope to fall below this first (hysteresis, one click per burst)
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
# band-pass -> |.| -> envelope low-pass -> trigger with hysteresis -> rate low-pass, all through our IIR class
class TypingSpeed:
    def __init__(self, env_fc=ENV_FC, trigger=TRIGGER, rearm=REARM): # optimise.py tries other settings
        self.bandpass = IIRfilter(SOS)
        self.envelope = IIRfilter(lowpass(env_fc))
        self.rate = IIRfilter(lowpass(RATE_FC))
        self.trigger = trigger
        self.rearm = rearm
        self.startup = int(0.1 * FS) # ignore the band-pass start-up transient (the step to the DC level)
        self.armed = True
        self.wpm = 0.0

    # x: one sample in ADC steps; returns the band-passed sample, its envelope and the click (0.5 keystrokes or 0)
    def process(self, x):
        y = self.bandpass.dofilter(x)
        env = self.envelope.dofilter(abs(y))

        click = 0.0
        if self.startup:
            self.startup -= 1
        elif self.armed and env > self.trigger:
            click = 0.5 # each key clicks twice (down and up), so a click is half a keystroke
            self.armed = False
        elif not self.armed and env < self.rearm:
            self.armed = True # the burst is over: ready for the next click

        self.wpm = self.rate.dofilter(click) * FS * 12 # keystrokes per second * 60 s / 5 keystrokes per word
        return y, env, click


# --- PLOTS ---
# plot a live run saved by typing_monitor.py (columns: raw, band-pass, envelope, click, WPM); used by reportCode.py too
def plot_run(out, name):
    t = np.arange(len(out)) / FS
    clicks = t[out[:, 3] > 0]
    fig, (ax_raw, ax_bp, ax_wpm) = plt.subplots(3, 1, sharex=True, figsize=(12, 8), layout="constrained")

    ax_raw.plot(t, out[:, 0], linewidth=0.5)
    ax_raw.set_title(f"{name}: raw")
    ax_raw.set_ylabel("ADC steps")

    marker_y = max(300, 1.05 * np.max(np.abs(out[:, 1]))) # click markers just above the largest peak
    ax_bp.plot(t, out[:, 1], linewidth=0.5, alpha=0.5, label="band-pass")
    ax_bp.plot(t, out[:, 2], linewidth=0.8, label="envelope")
    ax_bp.plot(clicks, np.full(len(clicks), marker_y), "kv", markersize=4, label="detected click")
    ax_bp.axhline(TRIGGER, color="k", linestyle=":") # dotted: trigger, dashed: re-arm
    ax_bp.axhline(REARM, color="k", linestyle="--")
    ax_bp.set_ylim(top=marker_y * 1.18)
    ax_bp.set_title(f"Band-pass {LOW}-{HIGH} Hz: {len(clicks)} clicks = {len(clicks) / 2:.1f} keystrokes detected")
    ax_bp.set_ylabel("ADC steps")
    ax_bp.legend(loc="upper right")

    ax_wpm.plot(t, out[:, 4])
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
            y, env, click = monitor.process(v)
            out.append((y, env, click, monitor.wpm))
        out = np.array(out) # columns: band-pass, envelope, click, WPM
        t = np.arange(len(x)) / fs
        clicks = t[out[:, 2] > 0]
        typed = (len(keys) - 1) / (keys[-1] - keys[0]) * fs * 12 # WPM from the key log

        ax.plot(t, out[:, 0], linewidth=0.5, alpha=0.5, label="band-pass")
        ax.plot(t, out[:, 1], linewidth=0.8, label="envelope")
        ax.plot(clicks, np.full(len(clicks), 260), "kv", markersize=4, label="detected click")
        for k in keys:
            ax.axvline(k / fs, color="r", alpha=0.3) # logged key presses
        ax.axhline(TRIGGER, color="k", linestyle=":") # dotted: trigger, dashed: re-arm
        ax.axhline(REARM, color="k", linestyle="--")
        ax.set_ylim(-260, 340)
        ax.set_title(f"{speed.capitalize()}: {len(keys)} keys logged, {len(clicks)} clicks = {len(clicks) / 2:.1f} keystrokes detected")

        ax_wpm.plot(t, out[:, 3], label=f"{speed} (key log: {typed:.0f} WPM)")
        print(f"{speed}: {len(keys)} keys, {len(clicks) / 2:.1f} detected, key log {typed:.0f} WPM, "
              f"monitor {np.mean(out[(keys[0] + keys[-1]) // 2 : keys[-1], 3]):.0f} WPM (mean over the 2nd half of the phrase)")

    axes[0].legend(loc="upper right")
    axes[-1].set_xlabel("Time (s)")
    fig.supylabel("Band-pass and envelope (ADC steps)")

    for limit, name in LEVELS:
        ax_wpm.axhline(limit, color="k", linestyle=":")
        ax_wpm.text(0.01, limit + 1, name, va="bottom",
                    transform=ax_wpm.get_yaxis_transform(), fontsize=8, alpha=0.8)
    ax_wpm.set_title("Typing speed from the detected clicks (rate low-pass)")
    ax_wpm.set_xlabel("Time (s)")
    ax_wpm.set_ylabel("Speed (WPM, 5 keystrokes per word)")
    ax_wpm.legend()

    save_fig(fig, "leaky_detection")
    save_fig(fig_wpm, "leaky_wpm")
    plt.show()
