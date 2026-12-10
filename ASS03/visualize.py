# Visualize piezo sensor data in the time domain (with key presses) and frequency domain (dBFS)
# Usage: python visualize.py [path/to/testN.tsv]

import re
import sys
from pathlib import Path
import numpy as np
from scipy.fft import fft
import matplotlib.pyplot as plt

BASE_DIR = Path(__file__).resolve().parent
DEFAULT_FILE = BASE_DIR / "data" / "ultra_test1.tsv"


def import_piezo_data(filename):
    """Load samples, sampling rate, VREF, and key presses from a .tsv recording."""
    path = Path(filename)
    if not path.exists():
        path = BASE_DIR / filename

    sample_rate = 1000.0
    vref = 1.5
    keys = []  # (sample_index, time_s, key)

    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            if not line.startswith("#"):
                break
            text = line[1:].strip()
            if text.startswith("fs"):
                m_fs = re.search(r"fs\s*=\s*([0-9.]+)", text)
                m_vref = re.search(r"VREF\s*=\s*([0-9.]+)", text)
                if m_fs:
                    sample_rate = float(m_fs.group(1))
                if m_vref:
                    vref = float(m_vref.group(1))
            else:
                parts = text.split("\t")
                if len(parts) == 3 and parts[0].isdigit():
                    keys.append((int(parts[0]), float(parts[1]), parts[2]))

    samples = np.atleast_1d(np.loadtxt(path))

    # Replace physically impossible ADC/Firmata glitch samples (< 0 or > 1, i.e. outside 0..VREF)
    bad = (samples < 0.0) | (samples > 1.0)
    if np.any(bad) and np.any(~bad):
        idx = np.arange(len(samples))
        samples[bad] = np.interp(idx[bad], idx[~bad], samples[~bad])
        print(f"Replaced {int(np.sum(bad))} out-of-range sample(s) (> VREF or < 0) via linear interpolation")

    return samples, sample_rate, vref, keys


# Function to plot piezo data in the time and frequency domain
def plot_piezo(name, sample_rate, vref, samples, keys):
    n = len(samples)
    time = np.arange(n) / sample_rate  # array of times
    voltage = samples * vref  # convert fraction of AREF to volts (0 to VREF)

    # Frequency domain (decibels relative to full scale, dBFS)
    # Normalise AC signal to [-1, 1] using full-scale peak amplitude VREF/2
    signal_fs = (voltage - np.mean(voltage)) / (vref / 2)
    signal_fft = (2 / n) * fft(signal_fs)  # single-sided amplitude (0 dBFS = full-scale sine)
    mag_fft = 20 * np.log10(np.maximum(np.abs(signal_fft), 1e-12))
    freqs = np.arange(n // 2) * sample_rate / n  # frequency bins up to sample_rate/2

    print(f"File: {name}, Sample Rate: {sample_rate:.2f} Hz, VREF: {vref} V, Keys: {len(keys)}")

    plt.figure(figsize=(12, 7))
    plt.suptitle(f"Piezo Analysis: {name}")

    # Time domain plot (0 to VREF, centred at VREF/2)
    plt.subplot(2, 1, 1)
    plt.title("Time domain")
    plt.plot(time, voltage, linewidth=0.7, label="Sensor (A0)")
    plt.axhline(vref / 2, color="tab:green", linestyle="--", linewidth=0.8, alpha=0.7, label=f"VREF/2 ({vref / 2:.2f} V)")
    for i, (_, key_t, key) in enumerate(keys):
        plt.axvline(key_t, color="tab:red", linestyle="--", linewidth=0.7, alpha=0.5, label="Key press" if i == 0 else None)
        plt.text(key_t, vref * 0.96, key, color="tab:red", fontsize=7, rotation=90, ha="right", va="top", clip_on=True)
    plt.xlim(0, n / sample_rate)
    plt.ylim(0, vref)
    plt.xlabel("Time (s)")
    plt.ylabel("Voltage (V)")
    plt.legend(loc="lower right", fontsize=8)

    # Frequency domain plot (dBFS)
    plt.subplot(2, 1, 2)
    plt.title("Frequency domain (DC removed)")
    plt.plot(freqs, mag_fft[:n // 2], linewidth=0.8)
    plt.xlim(0, sample_rate / 2)
    plt.xlabel("Frequency (Hz)")
    plt.ylabel("Magnitude (dBFS)")

    plt.tight_layout()  # stop axes overlapping


# Import piezo data & plot
if __name__ == "__main__":
    tsv_path = Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_FILE
    samples, sample_rate, vref, keys = import_piezo_data(tsv_path)
    plot_piezo(tsv_path.name, sample_rate, vref, samples, keys)
    plt.show()
