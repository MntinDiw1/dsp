# Task 1 - filter design: band-pass, leaky integrator (envelope), and rate low-pass
# main.py, typing_speed.py, typing_monitor.py and benchmark.py import the filters; the plots only run when this file is run

from pathlib import Path
import numpy as np
from scipy import signal
from iir_filter import IIRfilter


# --- FILTER DESIGN ---
FS = 1004.5 # measured sampling rate (Hz), StandardFirmata (good_test recordings: 1003.8 to 1004.7)

# 1st-order low-pass (matched z-transform): s = -2 pi fc -> z = exp(-2 pi fc / fs), unity DC gain
def lowpass(fc):
    a = float(np.exp(-2 * np.pi * fc / FS))
    return [[1.0 - a, 0.0, 0.0, 1.0, -a, 0.0]] # b2 = a2 = 0

# band-pass: removes DC, drift, 40 Hz desk ringing (-54 dB) and 50 Hz mains (-46 dB), keeps the keystroke clicks
LOW, HIGH = 150, 400 # Hz
SOS = signal.butter(4, [LOW, HIGH], "bandpass", fs=FS, output="sos") # 8th order = 4 sections

# leaky integrator (envelope): smooths |band-pass| into a positive bump per click
ENV_FC = 12.0 # Hz (time constant ~13.3 ms)
ENV_SOS = lowpass(ENV_FC)

# rate low-pass: smooths the clicks into a typing speed (WPM)
RATE_FC = 0.15 # Hz (time constant ~1.06 s)
RATE_SOS = lowpass(RATE_FC)


# --- LOAD & SPECTRA ---
BASE_DIR = Path(__file__).resolve().parent
RECORDINGS = ["slow", "medium", "fast", "ultra"] # data/recordings/good_test_<speed>.tsv
L = 256 # samples per window (~0.25 s)

# load data/recordings/<name>.tsv (made by record.py): samples in ADC steps, measured fs, sample index of each logged key
def load(name):
    path = BASE_DIR / "data" / "recordings" / f"{name}.tsv"
    with open(path) as f:
        header = [line[2:] for line in f if line.startswith("#")]
    fs = float(header[0].split()[2]) # measured fs saved by record.py
    keys = np.array([int(line.split("\t")[0]) for line in header[2:]])

    x = np.loadtxt(path) * 1023.0
    # serial glitches (above full scale, or a sudden jump to code 512): hold the previous sample
    bad = (x > 1023.0) | ((np.round(x) == 512) & (np.abs(np.diff(x, prepend=x[0])) > 20))
    for i in np.flatnonzero(bad):
        if i > 0:
            x[i] = x[i - 1]
    return x, fs, keys

# power spectrum averaged over windows in dBFS (0 dB = full-scale sine, amplitude 1023/2)
# offline analysis only, never in the real-time callback
def spectrum_dbfs(windows):
    window = np.hanning(L)
    scale = np.full(L // 2 + 1, 2.0 / np.sum(window)) # one-sided amplitude: double interior bins, not DC or Nyquist
    scale[0] = scale[-1] = 1.0 / np.sum(window)
    amp = [np.abs(np.fft.rfft(w * window)) * scale for w in windows]
    return 10 * np.log10(np.mean(np.square(amp), axis=0) / (1023 / 2) ** 2)

# envelope click peak heights after the start-up transient (offline calibration of the threshold, never in the callback)
def click_peaks(env, fs=FS):
    e = np.asarray(env)[int(0.15 * fs):]
    peaks, _ = signal.find_peaks(e, prominence=3.0, distance=int(0.03 * fs))
    return e[peaks]


# --- PLOTS ---
if __name__ == "__main__":
    import matplotlib.pyplot as plt
    from saveSVGPDF import save_fig # TODO (PRE-SUBMISSION): strip saveSVGPDF import/calls and remove saveSVGPDF.py
    fig, axes = plt.subplots(len(RECORDINGS), 1, sharex=True, sharey=True, figsize=(12, 8), layout="constrained")
    fig_spectra, (ax_key, ax_quiet) = plt.subplots(2, 1, sharex=True, sharey=True, figsize=(12, 8), layout="constrained")

    all_peaks = []
    for ax, speed in zip(axes, RECORDINGS):
        x, fs, keys = load(f"good_test_{speed}")

        # raw x (with DC) one sample at a time through our IIR class, as in real time
        bp = IIRfilter(SOS)
        env_filter = IIRfilter(ENV_SOS)
        y = []
        env = []
        for v in x.tolist():
            yv = bp.dofilter(v)
            y.append(yv)
            env.append(env_filter.dofilter(abs(yv)))

        peaks = click_peaks(env, fs)
        all_peaks.extend(peaks)
        print(f"{speed}: {len(peaks)} envelope peaks, mean peak {np.mean(peaks):.2f} ADC steps")

        x0 = x - np.mean(x) # remove DC only for plotting the raw trace and offline FFT spectra
        t = np.arange(len(x)) / fs
        ax.plot(t, x0, linewidth=0.4, alpha=0.45, label="raw (DC removed)")
        ax.plot(t, y, linewidth=0.5, label=f"band-pass {LOW}-{HIGH} Hz")
        ax.plot(t, env, linewidth=0.9, label=f"leaky envelope ({ENV_FC:g} Hz)")
        for k in keys:
            ax.axvline(k / fs, color="r", alpha=0.25) # logged key presses
        ax.set_title(f"{speed.capitalize()} (good_test_{speed})")

        # keystroke windows start 150 samples (~150 ms) before each logged key: the piezo leads the key log
        keystroke = [x0[k - 150 : k - 150 + L] for k in keys if 150 <= k <= len(x0) - L + 150]
        # quiet windows: no key press within 0.5 s of the window centre
        quiet = [x0[i : i + L] for i in range(0, len(x0) - L, L) if np.all(np.abs(keys - i - L / 2) > fs / 2)]
        f = np.fft.rfftfreq(L, 1 / fs)
        ax_key.plot(f, spectrum_dbfs(keystroke), label=speed)
        ax_quiet.plot(f, spectrum_dbfs(quiet), label=speed)

    axes[0].legend(loc="upper right")
    axes[-1].set_xlabel("Time (s)")
    fig.supylabel("Signal (ADC steps, DC removed)")

    ax_key.set_title("Keystroke spectra")
    ax_quiet.set_title("Quiet (noise floor) spectra")
    # band-pass response on a second y axis, over both spectra
    f_bp, H_bp = signal.sosfreqz(SOS, worN=np.linspace(1, FS / 2, 500, endpoint=False), fs=FS)
    for ax in (ax_key, ax_quiet):
        ax.set_ylabel("Power per bin (dBFS)")
        ax.legend()
        gain = ax.twinx()
        gain.plot(f_bp, 20 * np.log10(np.abs(H_bp)), "k:")
        gain.set_ylim(-40, 3)
        gain.set_ylabel("Band-pass gain (dB, dotted)")
        gain.grid(False)
    ax_quiet.set_xlabel("Frequency (Hz)")

    mean_peak = float(np.mean(all_peaks))
    print(f"Average envelope click peak ({len(all_peaks)} peaks): {mean_peak:.2f} ADC steps -> "
          f"50% static threshold: {0.5 * mean_peak:.1f} ADC steps")
    print("Band-pass SOS [b0, b1, b2, a0, a1, a2]:\n", SOS)
    print(f"Envelope LPF ({ENV_FC:g} Hz) SOS:", ENV_SOS)
    print(f"Rate LPF ({RATE_FC:g} Hz) SOS:", RATE_SOS)
    save_fig(fig, "t1_recordings")
    save_fig(fig_spectra, "t1_spectra")
    plt.show()
