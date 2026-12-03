# Plot a power spectrogram (0.1 s STFT, squared magnitude) of piezo sensor data with keystroke indicators
# Usage: python spectrogram.py [path/to/testN.tsv] [-noid]

import sys
from pathlib import Path
import numpy as np
from scipy.signal import stft
import matplotlib.pyplot as plt

from visualize import DEFAULT_FILE, import_piezo_data

WINDOW_S = 0.1          # STFT window length (s)
POWER = 1               # Exponent applied to |STFT| (higher = stronger noise suppression)
CLIP_PERCENTILE = 99.5  # Cap colour scale at this percentile (100 = no clipping; lower = brighter quiet keys)


# Function to plot piezo spectrogram (|STFT|^power) with key press indicators
def plot_spectrogram(name, sample_rate, vref, samples, keys, window_s=WINDOW_S, power=POWER, clip_percentile=CLIP_PERCENTILE, show_keys=True):
    n = len(samples)
    voltage = samples * vref  # convert fraction of AREF to volts (0 to VREF)

    # Normalise AC signal to [-1, 1] using full-scale peak amplitude VREF/2
    signal_fs = (voltage - np.mean(voltage)) / (vref / 2)

    # STFT with 0.1 s Hann window (75% overlap for smoother time resolution)
    nperseg = max(2, int(round(window_s * sample_rate)))
    noverlap = int(0.75 * nperseg)
    freqs, times, zxx = stft(
        signal_fs,
        fs=sample_rate,
        window="hann",
        nperseg=nperseg,
        noverlap=noverlap,
        scaling="spectrum",
    )

    # Single-sided magnitude raised to `power` on a linear scale to emphasise peaks over background noise
    mag = 2 * np.abs(zxx)
    mag[0, :] /= 2
    if nperseg % 2 == 0:
        mag[-1, :] /= 2
    spec = mag ** power

    print(f"File: {name}, Sample Rate: {sample_rate:.2f} Hz, VREF: {vref} V, Window: {window_s} s ({nperseg} samples), Power: ^{power}, Keys: {len(keys)}")

    vmax = float(np.percentile(spec, clip_percentile))

    plt.figure(figsize=(12, 6))
    plt.title(f"Piezo Spectrogram: {name} (STFT = {window_s} s, |STFT|^{power})")
    plt.pcolormesh(times, freqs, spec, shading="auto", cmap="viridis", vmin=0, vmax=vmax)
    plt.colorbar(label=f"|STFT|$^{{{power}}}$ (FS$^{{{power}}}$)")

    # Keystroke indicators
    if show_keys:
        for i, (_, key_t, key) in enumerate(keys):
            plt.axvline(key_t, color="white", linestyle="--", linewidth=0.7, alpha=0.6, label="Key press" if i == 0 else None)
            plt.text(
                key_t,
                (sample_rate / 2) * 0.98,
                key,
                color="white",
                fontsize=7,
                rotation=90,
                ha="right",
                va="top",
                clip_on=True,
                bbox=dict(facecolor="black", alpha=0.45, edgecolor="none", pad=1),
            )

    plt.xlim(0, n / sample_rate)
    plt.ylim(0, sample_rate / 2)
    plt.xlabel("Time (s)")
    plt.ylabel("Frequency (Hz)")
    if show_keys and keys:
        plt.legend(loc="lower right", fontsize=8)

    plt.tight_layout()  # stop axes overlapping


# Import piezo data & plot
if __name__ == "__main__":
    args = sys.argv[1:]
    show_keys = "-noid" not in args
    file_args = [a for a in args if a != "-noid"]
    tsv_path = Path(file_args[0]) if file_args else DEFAULT_FILE
    samples, sample_rate, vref, keys = import_piezo_data(tsv_path)
    plot_spectrogram(tsv_path.name, sample_rate, vref, samples, keys, show_keys=show_keys)
    plt.show()
