# Task 1 - filter design: the recordings and their spectra (keystrokes vs quiet), recorded with record.py
# typing_speed.py and typing_monitor.py import from here; the plots only run when this file is run

from pathlib import Path
import numpy as np
import matplotlib.pyplot as plt
from scipy import signal
from iir_filter import IIRfilter


FS = 1004.5 # measured sampling rate (Hz), StandardFirmata (good_test recordings: 1003.8 to 1004.7)
LOW, HIGH = 102, 393 # band-pass edges (Hz): removes DC, drift, mains and the 40 Hz ringing, keeps the keystroke spikes
SOS = signal.butter(4, [LOW, HIGH], 'bandpass', fs=FS, output='sos') # 8th order = 4 sections: 40 Hz -37 dB, 50 Hz -29 dB

BASE_DIR = Path(__file__).resolve().parent
RECORDINGS = ["slow", "medium", "fast", "ultra"] # data/recordings/good_test_<speed>.tsv: Dell keyboard, StandardFirmata
L = 256 # samples per window (~0.25 s)


# load a recording: samples in ADC steps, measured fs and the sample index of each logged key press
def load(speed):
    path = BASE_DIR / "data" / "recordings" / f"good_test_{speed}.tsv"
    with open(path) as f:
        header = [line[2:] for line in f if line.startswith("#")]
    fs = float(header[0].split()[2]) # measured fs saved by record.py
    keys = np.array([int(line.split("\t")[0]) for line in header[2:]])

    x = np.loadtxt(path)
    x[(x > 1) | (np.round(x * 1023) == 512)] = np.median(x) # glitches: ~16 and single samples at code 512
    return x * 1023, fs, keys

# power spectrum averaged over windows in dBFS: 0 dB = full-scale sine (amplitude 1023/2 ADC steps)
# offline analysis only, never in the callback
def spectrum_dbfs(windows):
    window = np.hanning(L)
    amplitude = [np.abs(np.fft.rfft(w * window)) * 2 / np.sum(window) for w in windows] # sine amplitude per bin
    return 10*np.log10(np.mean(np.square(amplitude), axis=0) / (1023/2)**2)


# --- PLOTS ---
if __name__ == "__main__":
    from saveSVGPDF import save_fig
    fig, axes = plt.subplots(len(RECORDINGS), 1, sharex=True, sharey=True, figsize=(12, 8), layout="constrained") # one row each
    fig_spectra, (ax_key, ax_quiet) = plt.subplots(2, 1, sharex=True, sharey=True, figsize=(12, 8), layout="constrained")

    for ax, speed in zip(axes, RECORDINGS):
        x, fs, keys = load(speed)
        x = x - np.mean(x) # remove DC
        chain = IIRfilter(SOS) # our filter, one sample at a time as in real time
        y = [chain.dofilter(v) for v in x]

        t = np.arange(len(x)) / fs
        ax.plot(t, x, linewidth=0.5, label="raw")
        ax.plot(t, y, linewidth=0.5, label=f"band-pass {LOW}-{HIGH} Hz")
        for k in keys:
            ax.axvline(k / fs, color="r", alpha=0.3) # logged key presses
        ax.set_title(f"{speed.capitalize()} (good_test_{speed})")

        # keystroke windows start 150 samples (~150 ms) before each logged key: the piezo leads the key log
        keystroke = [x[k-150 : k-150+L] for k in keys if 150 <= k <= len(x) - L + 150]
        # quiet windows: no key press within 0.5 s of the window centre
        quiet = [x[i : i+L] for i in range(0, len(x) - L, L) if np.all(np.abs(keys - i - L/2) > fs/2)]
        f = np.fft.rfftfreq(L, 1/fs)
        ax_key.plot(f, spectrum_dbfs(keystroke), label=speed)
        ax_quiet.plot(f, spectrum_dbfs(quiet), label=speed)

    axes[0].legend(loc="upper right")
    axes[-1].set_xlabel("Time (s)")
    fig.supylabel("Signal (ADC steps, DC removed)")

    ax_key.set_title("Keystroke spectra")
    ax_quiet.set_title("Quiet (noise floor) spectra")
    # band-pass response on a second y axis, over both spectra
    f_bp, H_bp = signal.sosfreqz(SOS, worN=np.linspace(1, FS/2, 500, endpoint=False), fs=FS) # H = 0 at DC and fs/2
    for ax in (ax_key, ax_quiet):
        ax.set_ylabel("Power per bin (dBFS)")
        ax.legend()
        gain = ax.twinx()
        gain.plot(f_bp, 20*np.log10(np.abs(H_bp)), "k:")
        gain.set_ylim(-40, 3)
        gain.set_ylabel("Band-pass gain (dB, dotted)")
        gain.grid(False)
    ax_quiet.set_xlabel("Frequency (Hz)")

    print("SOS coefficients [b0, b1, b2, a0, a1, a2]:\n", SOS)
    save_fig(fig, "t1_recordings")
    save_fig(fig_spectra, "t1_spectra")
    plt.show()
