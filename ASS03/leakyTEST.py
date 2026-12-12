# Test: band-pass -> abs() -> 1st-order IIR leaky integrator (envelope) -> hysteresis click detector
# TEST ONLYYYYYY!!!!

import numpy as np
import matplotlib.pyplot as plt
from iir_filter import IIRfilter
from filter_design import FS, SOS, RECORDINGS, load
from typing_speed import RATE_FC, LEVELS, lowpass


ENV_FC = 40 # Hz: leaky integrator cut-off (~4 ms time constant, smooths clicks into bumps)
HIGH_THR = 15 # ADC steps: trigger a click when the envelope rises above this
LOW_THR = 10 # ADC steps: re-arm only once the envelope drops below this (hysteresis)
STARTUP = int(0.1 * FS) # ignore the band-pass start-up transient


class EnvelopeTypingSpeed:
    def __init__(self):
        self.bandpass = IIRfilter(SOS)
        self.envelope = IIRfilter(lowpass(ENV_FC))
        self.rate = IIRfilter(lowpass(RATE_FC))
        self.startup = STARTUP
        self.armed = True
        self.wpm = 0.0

    def process(self, x):
        y = self.bandpass.dofilter(x)
        env = self.envelope.dofilter(abs(y))

        click = 0.0
        if self.startup:
            self.startup -= 1
        elif self.armed and env > HIGH_THR:
            click = 0.5 # key-down and key-up each make one bump
            self.armed = False
        elif not self.armed and env < LOW_THR:
            self.armed = True

        self.wpm = self.rate.dofilter(click) * FS * 12
        return y, env, click


if __name__ == "__main__":
    fig, axes = plt.subplots(len(RECORDINGS), 1, sharex=True, sharey=True, figsize=(12, 8), layout="constrained")
    fig_zoom, ax_zoom = plt.subplots(figsize=(12, 4), layout="constrained")
    fig_wpm, ax_wpm = plt.subplots(figsize=(12, 5), layout="constrained")

    for ax, speed in zip(axes, RECORDINGS):
        x, fs, keys = load(speed)
        monitor = EnvelopeTypingSpeed()
        out = np.array([(*monitor.process(v), monitor.wpm) for v in x]) # band-pass, env, click, WPM
        t = np.arange(len(x)) / fs
        clicks = t[out[:, 2] > 0]
        typed = (len(keys) - 1) / (keys[-1] - keys[0]) * fs * 12

        ax.plot(t, np.abs(out[:, 0]), linewidth=0.4, alpha=0.35, label="|band-pass|")
        ax.plot(t, out[:, 1], linewidth=1.0, label=f"envelope (LPF {ENV_FC} Hz)")
        ax.plot(clicks, np.full(len(clicks), 90), "kv", markersize=4, label="detected click")
        for k in keys:
            ax.axvline(k / fs, color="r", alpha=0.25)
        ax.axhline(HIGH_THR, color="k", linestyle=":")
        ax.axhline(LOW_THR, color="k", linestyle="--", alpha=0.5)
        ax.set_ylim(0, 110)
        ax.set_title(f"{speed.capitalize()}: {len(keys)} keys logged, {len(clicks)} clicks = {len(clicks) / 2:.1f} detected")

        if speed == "slow":
            m = (t >= 6.0) & (t <= 8.0) # zoom onto a few keystrokes to show the smooth bumps
            ax_zoom.plot(t[m], np.abs(out[m, 0]), linewidth=0.6, alpha=0.4, label="|band-pass|")
            ax_zoom.plot(t[m], out[m, 1], linewidth=1.4, label=f"envelope (LPF {ENV_FC} Hz)")
            c_zoom = clicks[(clicks >= 6.0) & (clicks <= 8.0)]
            ax_zoom.plot(c_zoom, np.full(len(c_zoom), HIGH_THR), "kv", markersize=5, label="detected click")
            ax_zoom.axhline(HIGH_THR, color="k", linestyle=":", label=f"high threshold ({HIGH_THR})")
            ax_zoom.axhline(LOW_THR, color="k", linestyle="--", alpha=0.6, label=f"low threshold ({LOW_THR})")
            ax_zoom.set_title("Zoomed view (slow, 6-8 s): |band-pass| vs IIR leaky integrator envelope")
            ax_zoom.set_xlabel("Time (s)")
            ax_zoom.set_ylabel("Amplitude (ADC steps)")
            ax_zoom.legend(loc="upper right")

        ax_wpm.plot(t, out[:, 3], label=f"{speed} (key log: {typed:.0f} WPM)")
        quiet_max = np.max(out[STARTUP : keys[0] - int(0.5 * fs), 1])
        print(f"{speed}: {len(keys)} keys, {len(clicks) / 2:.1f} detected, quiet env max {quiet_max:.2f}, "
              f"key log {typed:.0f} WPM, monitor {np.mean(out[(keys[0] + keys[-1]) // 2 : keys[-1], 3]):.0f} WPM")

    axes[0].legend(loc="upper right")
    axes[-1].set_xlabel("Time (s)")
    fig.supylabel("Amplitude (ADC steps)")

    for limit, name in LEVELS:
        ax_wpm.axhline(limit, color="k", linestyle=":")
        ax_wpm.text(0.01, limit + 1, name, va="bottom", transform=ax_wpm.get_yaxis_transform(), fontsize=8)
    ax_wpm.set_title("Typing speed from IIR envelope detector")
    ax_wpm.set_xlabel("Time (s)")
    ax_wpm.set_ylabel("Speed (WPM)")
    ax_wpm.legend()

    plt.show()
