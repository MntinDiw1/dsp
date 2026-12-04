# Task 1 - filter design: the recordings and their spectra (keystrokes vs quiet), recorded with record.py
# typing_monitor.py imports FS, LOW, HIGH and SOS from here; the plots only run when this file is run

from pathlib import Path
import numpy as np
import matplotlib.pyplot as plt
from scipy import signal
from iir_filter import IIRfilter

FS = 1004.5 # measured sampling rate (Hz), StandardFirmata (good_test recordings: 1003.8 to 1004.7)
LOW, HIGH = 100, 450 # band-pass edges (Hz): removes DC, drift, mains and the 40 Hz ringing, keeps the keystroke spikes
SOS = signal.butter(2, [LOW, HIGH], 'bandpass', fs=FS, output='sos')

BASE_DIR = Path(__file__).resolve().parent
RECORDINGS = ["slow", "medium", "fast", "ultra"] # data/good_test_<speed>.tsv: Dell keyboard, StandardFirmata
L = 256 # samples per window (~0.25 s)

# power spectrum averaged over windows (offline analysis only, never in the callback)
def spectrum(windows):
    return np.mean([np.abs(np.fft.rfft(w * np.hanning(L)))**2 for w in windows], axis=0)

if __name__ == "__main__":
    fig, axes = plt.subplots(len(RECORDINGS), 1, sharex=True, sharey=True, layout="constrained") # one row each
    fig_spectra, (ax_key, ax_quiet) = plt.subplots(1, 2, sharey=True, layout="constrained")
    for ax, speed in zip(axes, RECORDINGS):
        path = BASE_DIR / "data" / f"good_test_{speed}.tsv"
        header = [line[2:] for line in open(path) if line.startswith("#")]
        fs = float(header[0].split()[2]) # measured fs saved by record.py
        keys = np.array([int(line.split("\t")[0]) for line in header[2:]]) # sample index of each key press
        x = np.loadtxt(path)
        x[(x > 1) | (np.round(x * 1023) == 512)] = np.median(x) # glitches: ~16 and single samples at code 512
        x = (x - np.mean(x)) * 1023 # remove DC, in ADC steps
        chain = IIRfilter(SOS) # our filter, one sample at a time as in real time
        y = [chain.dofilter(v) for v in x]
        t = np.arange(len(x)) / fs
        ax.plot(t, x, linewidth=0.5, label="raw")
        ax.plot(t, y, linewidth=0.5, label=f"band-pass {LOW}-{HIGH} Hz")
        for k in keys:
            ax.axvline(k / fs, color="r", alpha=0.3) # logged key presses
        ax.set_title(f"good_test_{speed}")
        # keystroke windows start 150 samples (~150 ms) before each logged key: the piezo leads the key log
        keystroke = [x[k-150 : k-150+L] for k in keys if 150 <= k <= len(x) - L + 150]
        # quiet windows: no key press within 0.5 s of the window centre
        quiet = [x[i : i+L] for i in range(0, len(x) - L, L) if np.all(np.abs(keys - i - L/2) > fs/2)]
        f = np.fft.rfftfreq(L, 1/fs)
        ax_key.plot(f, 10*np.log10(spectrum(keystroke)), label=speed)
        ax_quiet.plot(f, 10*np.log10(spectrum(quiet)), label=speed)

    axes[0].legend(loc="upper right")
    axes[-1].set_xlabel("Time (s)")
    fig.supylabel("Signal (ADC steps, DC removed)")
    ax_key.set_title("good_test_x: keystrokes")
    ax_quiet.set_title("good_test_x: quiet (noise floor)")
    ax_key.set_ylabel("Power (dB)")
    # band-pass response on a second y axis, over both spectra
    f_bp, H_bp = signal.sosfreqz(SOS, worN=np.linspace(1, FS/2, 500, endpoint=False), fs=FS) # H = 0 at DC and fs/2
    for ax in (ax_key, ax_quiet):
        ax.set_xlabel("Frequency (Hz)")
        ax.legend(loc="lower left")
        gain = ax.twinx()
        gain.plot(f_bp, 20*np.log10(np.abs(H_bp)), "k:")
        gain.set_ylim(-40, 3)
    gain.set_ylabel("Band-pass gain (dB, dotted)")
    print("SOS coefficients [b0, b1, b2, a0, a1, a2]:\n", SOS)
    plt.show()
