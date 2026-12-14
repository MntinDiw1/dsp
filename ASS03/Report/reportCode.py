# report code: makes the report's figures and comparison tables from the submitted scripts and recordings
# python Report/reportCode.py: saves the figures as PDF to Report/figs/, prints the tables, then shows the zoomed figure

from pathlib import Path
import runpy
import sys
import time
import numpy as np
import matplotlib.pyplot as plt
from scipy import signal

CODE_DIR = Path(__file__).resolve().parent.parent # folder of the submitted scripts and data/
FIGS_DIR = CODE_DIR / "Report" / "figs"
sys.path.insert(0, str(CODE_DIR)) # lets this file import the submitted scripts
from iir_filter import IIRfilter
from filter_design import FS, lowpass, load, click_peaks
from filter_design import RATE_SOS
from typing_speed import TypingSpeed, THRESHOLD, WPM_SCALE, LEVELS, level

plt.rcParams.update({"font.size": 9, "axes.titlesize": 9, "legend.fontsize": 8, "axes.grid": True, "grid.alpha": 0.35})
SPEEDS = ["slow", "medium", "fast", "ultra"]


# save a figure at the report's text width (7 in) as vector PDF
def save(fig, name):
    w, h = fig.get_size_inches()
    fig.set_size_inches(7, 7 * h / w)
    FIGS_DIR.mkdir(parents=True, exist_ok=True)
    fig.savefig(FIGS_DIR / f"{name}.pdf")


# --- FIGURES OF THE SUBMITTED SCRIPTS ---
# each script runs as it would on its own; its figures are saved here instead of shown
# benchmark.py is not re-run: the report quotes the timings of the run its figure came from
show = plt.show
plt.show = lambda: None
for script, names in [("filter_design.py", [None, "t1_spectra"]), ("test_iir.py", ["t2_tests"])]:
    runpy.run_path(str(CODE_DIR / script), run_name="__main__")
    for number, name in zip(plt.get_fignums(), names):
        if name:
            save(plt.figure(number), name)
    plt.close("all")
plt.show = show

# live run quoted in the report, saved by typing_monitor.py
live = np.loadtxt(CODE_DIR / "data" / "monitor" / "monitor13.tsv")
print(f"monitor13: {len(live) / FS:.1f} s, {np.sum(live[:, 3]):.1f} keystrokes detected (header: detected and typed), "
      f"raw from {live[:, 0].min():.0f} to {live[:, 0].max():.0f} steps, {np.sum(live[:, 0] >= 1023)} samples at full scale")



# --- EARLIER DETECTORS ---
# as they were in git, with the same process() as TypingSpeed: one sample in, (band-pass, envelope, click) out

# first design: threshold on |band-pass| itself, then a 40 ms hold-off so a click is counted once
class HoldOff(TypingSpeed):
    def __init__(self, threshold):
        super().__init__(threshold)
        self.hold = 0

    def process(self, x):
        y = self.bandpass.dofilter(x)
        click = 0.0
        if self.startup:
            self.startup -= 1
        elif self.hold:
            self.hold -= 1
        elif abs(y) > self.threshold:
            click = 0.5
            self.hold = int(0.04 * FS)
        self.wpm = self.rate.dofilter(click) * WPM_SCALE
        return y, 0.0, click

# envelope with a dynamic threshold: follows each click up to its peak, then decays back to a floor of 4 ADC steps
class Dynamic(TypingSpeed):
    def __init__(self):
        super().__init__(4.0)
        self.tracking = False
        self.decay = float(np.exp(-1 / (0.01 * FS))) # 10 ms time constant

    def process(self, x):
        y = self.bandpass.dofilter(x)
        env = self.envelope.dofilter(abs(y))
        click = 0.0
        if self.startup:
            self.startup -= 1
        elif self.tracking:
            if env > self.threshold:
                self.threshold = env # follow the click up to its peak
            elif env < 0.55 * self.threshold:
                self.tracking = False # past the peak: decay from here
        else:
            self.threshold = 4.0 + (self.threshold - 4.0) * self.decay
            if env > self.threshold:
                click = 0.5
                self.threshold = env
                self.tracking = True
        self.wpm = self.rate.dofilter(click) * WPM_SCALE
        return y, env, click

# swap in other cut-offs (Hz): band-pass edges, envelope and rate low-pass
def setup(detector, band=(150, 400), env_fc=12.0, rate_fc=0.15):
    detector.bandpass = IIRfilter(signal.butter(4, band, "bandpass", fs=FS, output="sos"))
    detector.envelope = IIRfilter(lowpass(env_fc))
    detector.rate = IIRfilter(lowpass(rate_fc))
    return detector


# --- SCORING ---
RECORDINGS = {group: {speed: load(f"{group}_{speed}") for speed in SPEEDS} for group in ("good_test", "noisy_test")}

# replay one recording through a new detector: detected, typed, false clicks (nobody typing), typed and shown WPM
def replay(make, x, fs, keys):
    detector = make()
    clicks, wpm = np.zeros(len(x)), np.zeros(len(x))
    for i, v in enumerate(x.tolist()):
        clicks[i] = detector.process(v)[2]
        wpm[i] = detector.wpm
    typing = slice(keys[0] - int(0.5 * fs), keys[-1] + int(0.5 * fs))
    false = 2 * (np.sum(clicks) - np.sum(clicks[typing]))
    typed = (len(keys) - 1) / (keys[-1] - keys[0]) * fs * 12 # WPM from the key log
    shown = np.mean(wpm[(keys[0] + keys[-1]) // 2 : keys[-1]]) # second half of the phrase: the rate filter has settled
    return np.sum(clicks), len(keys), false, typed, shown

# miscounted keystrokes, false clicks and speed levels right, over the four recordings of each set
def score(label, make):
    line = label
    for group in RECORDINGS:
        runs = [replay(make, *RECORDINGS[group][speed]) for speed in SPEEDS]
        miscounted = sum(abs(detected - typed) for detected, typed, *_ in runs)
        levels = sum(level(shown) == level(typed_wpm) for *_, typed_wpm, shown in runs)
        line += (f" | {group}: detected {sum(r[0] for r in runs):.1f} of {sum(r[1] for r in runs)}, miscounted {miscounted:.1f}, "
                 f"false clicks {sum(r[2] for r in runs):.0f}, levels {levels}/4")
    print(line)

# time per sample of process() in us: best of 10 replays of good_test_ultra
# the detectors take turns, so a change of CPU clock (laptop power saving) affects them all alike
def costs(makers):
    x = RECORDINGS["good_test"]["ultra"][0].tolist()
    best = [1.0] * len(makers)
    for _ in range(10):
        for i, make in enumerate(makers):
            detector = make()
            start = time.perf_counter()
            for v in x:
                detector.process(v)
            best[i] = min(best[i], (time.perf_counter() - start) / len(x))
    return [b * 1e6 for b in best]


# --- DESIGN STEPS (Table 2) ---
STEPS = {"first design: |band-pass 100-450 Hz| > 25, 40 ms hold-off, rate 0.2 Hz": lambda: setup(HoldOff(25), (100, 450), rate_fc=0.2),
         "same hold-off on the final band (150-400 Hz, > 20)": lambda: setup(HoldOff(20)),
         "12 Hz envelope, dynamic threshold": Dynamic,
         "12 Hz envelope, static threshold 11.4 (final)": TypingSpeed}
print("\nDesign steps")
for (label, make), us in zip(STEPS.items(), costs(list(STEPS.values()))):
    score(f"{label}: {us:.2f} us/sample", make)
print(f"final design (last step): {us:.2f} us per sample, {us * FS / 1e4:.2f}% of the sampling interval")


# --- CUT-OFFS, ONE AT A TIME (Table 3) ---
# the threshold follows the rule of filter_design.py: half the mean envelope click peak of good_test
def calibrate(band=(150, 400), env_fc=12.0):
    peaks = []
    for x, fs, keys in RECORDINGS["good_test"].values():
        detector = setup(TypingSpeed(), band, env_fc)
        peaks.extend(click_peaks([detector.process(v)[1] for v in x.tolist()], fs))
    return round(0.5 * float(np.mean(peaks)), 1)

print("\nCut-offs, one at a time")
for label, change in {"final": {}, "low edge 100 Hz": {"band": (100, 400)}, "low edge 200 Hz": {"band": (200, 400)},
                      "high edge 350 Hz": {"band": (150, 350)}, "high edge 450 Hz": {"band": (150, 450)},
                      "envelope 6 Hz": {"env_fc": 6.0}, "envelope 25 Hz": {"env_fc": 25.0},
                      "rate 0.08 Hz": {"rate_fc": 0.08}, "rate 0.3 Hz": {"rate_fc": 0.3}}.items():
    threshold = THRESHOLD # the rate low-pass does not change the clicks
    if "band" in change or "env_fc" in change:
        threshold = calibrate(change.get("band", (150, 400)), change.get("env_fc", 12.0))
    score(f"{label}, threshold {threshold}", lambda: setup(TypingSpeed(threshold), **change))


# --- REPLAY OF THE FINAL DESIGN (Table 5) ---
print("\nFinal design, per recording")
for group in RECORDINGS:
    for speed in SPEEDS:
        detected, typed, false, typed_wpm, shown = replay(TypingSpeed, *RECORDINGS[group][speed])
        print(f"{group}_{speed}: {typed} keys, {detected:.1f} detected, {false:.0f} false clicks, "
              f"typed {typed_wpm:.1f} WPM ({level(typed_wpm)}), shown {shown:.1f} WPM ({level(shown)})")


# --- SPEED RAMP: DETECTION AGAINST TYPING SPEED (Figure 9) ---
x, fs, keys = load("ramp_test")
detector = TypingSpeed()
clicks, wpm = np.zeros(len(x)), np.zeros(len(x))
for i, v in enumerate(x.tolist()):
    clicks[i] = detector.process(v)[2]
    wpm[i] = detector.wpm
key_log = np.zeros(len(x))
key_log[keys[keys < len(x)]] = 1
rate = IIRfilter(RATE_SOS)
typed = np.array([rate.dofilter(k) for k in key_log]) * WPM_SCALE # same rate filter as the clicks (main.py)

lead = int(0.15 * fs) # margin: the piezo click comes a few tens of ms before the key is logged
print("\nSpeed ramp, five parts of 26 keys")
part_wpm, part_found = [], []
for part in np.array_split(np.arange(len(keys)), 5):
    first, last = keys[part[0]], keys[part[-1]]
    end = keys[part[-1] + 1] - lead if part[-1] + 1 < len(keys) else last + int(0.5 * fs)
    detected = np.sum(clicks[first - lead : end])
    part_wpm.append((len(part) - 1) / (last - first) * fs * 12)
    part_found.append(100 * detected / len(part))
    print(f"typed {part_wpm[-1]:.0f} WPM: {detected:.1f} of {len(part)} detected ({part_found[-1]:.0f}%)")

t = np.arange(len(x)) / fs
shown = (t >= keys[0] / fs - 3) & (t <= keys[-1] / fs + 3) # the typing, not the silence around it
fig, (ax_wpm, ax_part) = plt.subplots(1, 2, figsize=(7, 2.8), width_ratios=[2.2, 1], layout="constrained")
ax_wpm.plot(t[shown], typed[shown], color="tab:gray", label="typed (key log)")
ax_wpm.plot(t[shown], wpm[shown], color="tab:blue", label="detected")
for limit, name in LEVELS[:-1]:
    ax_wpm.axhline(limit, color="k", linewidth=0.6, linestyle=":")
    ax_wpm.text(t[shown][0] + 0.3, limit + 1.5, name, fontsize=7)
ax_wpm.set_xlabel("Time (s)")
ax_wpm.set_ylabel("Speed (WPM)")
ax_wpm.set_title("Typing speed over the ramp")
ax_wpm.legend(loc="upper left")
ax_part.bar([f"{w:.0f}" for w in part_wpm], part_found, color="tab:blue")
for i, p in enumerate(part_found):
    ax_part.text(i, p + 1.5, f"{p:.0f}%", ha="center", fontsize=7)
ax_part.set_ylim(0, 105)
ax_part.set_xlabel("Typed speed (WPM)")
ax_part.set_ylabel("Keys detected (%)")
ax_part.set_title("Detection against speed")
ax_part.grid(axis="x", visible=False)
save(fig, "t4_ramp")
plt.close(fig)


# --- GLITCHES ---
# good_test was recorded raw: single samples jumping to code 512 while nobody types
print("\nGlitches in the quiet parts of good_test")
for speed in SPEEDS:
    raw = np.loadtxt(CODE_DIR / "data" / "recordings" / f"good_test_{speed}.tsv") * 1023
    keys = RECORDINGS["good_test"][speed][2]
    for quiet in (raw[: keys[0] - int(0.5 * FS)], raw[keys[-1] + int(0.5 * FS) :]):
        jump = np.abs(np.diff(quiet))
        spikes = np.flatnonzero((jump[:-1] > 20) & (jump[1:] > 20)) + 1
        print(f"{speed}: {len(quiet) / FS:.1f} s quiet, spikes at codes {np.round(quiet[spikes]).tolist()}")


# --- ANALOGUE FRONT-END FREQUENCY RESPONSE (LTspice, Figure 2) ---
# LTspice AC sweep exports: Freq.\t(gain_dB,phase_deg)
def load_ltspice(path):
    freq, mag = [], []
    for line in path.read_text(encoding="latin-1").splitlines()[1:]:
        if not line.strip():
            continue
        f, val = line.split("\t")
        db = float(val.split("dB")[0].lstrip("("))
        freq.append(float(f))
        mag.append(10 ** (db / 20)) # dB -> linear voltage gain |A|
    return np.array(freq), np.array(mag)

ltspice_dir = CODE_DIR / "Cirucit" / "LTSpice Data"
f_piezo, a_piezo = load_ltspice(ltspice_dir / "Piezo response.txt")
f_lpf, a_lpf = load_ltspice(ltspice_dir / "LPF.txt")
assert np.allclose(f_piezo, f_lpf), "LTspice frequency grids do not match"
a_overall = a_piezo * a_lpf # MCP6271 buffer isolates the two stages: A_overall = A_piezo * A_LPF

fc_piezo = float(10 ** np.interp(1 / np.sqrt(2), a_piezo, np.log10(f_piezo)))
fc_lpf = float(10 ** np.interp(1 / np.sqrt(2), a_lpf[::-1], np.log10(f_lpf[::-1])))
a_150, a_400, a_nyq = [float(np.interp(f, f_piezo, a_overall)) for f in (150.0, 400.0, FS / 2)]
print(f"\nAnalogue front end (LTspice): piezo HPF fc = {fc_piezo:.2f} Hz, LPF fc = {fc_lpf:.1f} Hz, "
      f"combined |A| = {a_150:.3f} ({20 * np.log10(a_150):.2f} dB) at 150 Hz, "
      f"{a_400:.3f} ({20 * np.log10(a_400):.2f} dB) at 400 Hz, "
      f"{a_nyq:.3f} ({20 * np.log10(a_nyq):.2f} dB) at Nyquist ({FS / 2:.1f} Hz)")

fig, ax = plt.subplots(figsize=(7, 3.6), layout="constrained")
ymin, ymax = 0.01, 1.5
ax.loglog(f_piezo, a_piezo, color="tab:blue", linestyle="--", linewidth=1.4,
          label=f"Piezo high-pass ($|A_{{\\mathrm{{piezo}}}}|$, $f_c \\approx {fc_piezo:.1f}$ Hz)", zorder=4)
ax.loglog(f_lpf, a_lpf, color="tab:orange", linestyle="-.", linewidth=1.4,
          label=f"RC anti-alias LPF ($|A_{{\\mathrm{{LPF}}}}|$, $f_c \\approx {fc_lpf:.1f}$ Hz)", zorder=5)
ax.loglog(f_piezo, a_overall, color="black", linewidth=2.3, alpha=0.85,
          label=r"Combined ($|A_{\mathrm{overall}}| = |A_{\mathrm{piezo}}| \cdot |A_{\mathrm{LPF}}|$)", zorder=3)
ax.axhline(1 / np.sqrt(2), color="0.45", linestyle=":", linewidth=0.9, zorder=2)
ax.text(0.115, 0.93 / np.sqrt(2), r"$-3$ dB ($1/\sqrt{2} \approx 0.707$)", fontsize=7.5, color="0.35", va="top")

ax.set_xlim(f_piezo[0], f_piezo[-1])
ax.set_ylim(ymin, ymax)
ax.grid(True, which="major", alpha=0.4)
ax.grid(True, which="minor", alpha=0.18, linestyle=":")
ax.set_title("Analogue front-end frequency response (LTspice AC sweep)")
ax.set_xlabel("Frequency (Hz)")
ax.set_ylabel(r"Magnitude gain $|A|$")
ax.legend(loc="lower right", framealpha=0.94)

save(fig, "t1_frontend")
plt.close(fig)


# --- ZOOM: KEYSTROKES AT LOW AND HIGH SPEED (Figure 5) ---
fig, axes = plt.subplots(3, 2, sharex="col", figsize=(7, 5.4), layout="constrained")
for col, (name, title, t0, t1) in enumerate([("good_test_slow", "Slow typing (good_test_slow, 29 WPM)", 6.95, 8.05),
                                             ("ramp_test", "Fast typing (ramp_test, about 110 WPM)", 30.1, 31.3)]):
    x, fs, keys = load(name)
    detector = TypingSpeed()
    out = np.array([detector.process(v) for v in x.tolist()]) # band-pass, envelope, click
    t = np.arange(len(x)) / fs
    shown = (t >= t0) & (t <= t1)
    clicks = t[shown][out[shown, 2] > 0]

    axes[0, col].plot(t[shown], x[shown], linewidth=0.8)
    axes[0, col].set_title(title)
    axes[1, col].plot(t[shown], out[shown, 0], linewidth=0.8, color="tab:orange")
    axes[2, col].plot(t[shown], out[shown, 1], linewidth=1.0, color="tab:green", label="envelope")
    axes[2, col].axhline(THRESHOLD, color="tab:red", linewidth=0.9, linestyle="--", label="threshold")
    axes[2, col].plot(clicks, np.full(len(clicks), 1.12 * np.max(out[shown, 1])), "kv", markersize=4, label="detected click")
    axes[2, col].set_xlabel("Time (s)")
    for ax in axes[:, col]:
        for k in keys[(keys >= t0 * fs) & (keys <= t1 * fs)]:
            ax.axvline(k / fs, color="r", alpha=0.3, label="logged key press") # logged key presses
axes[0, 0].set_ylabel("Raw (ADC steps)")
axes[1, 0].set_ylabel("Band-pass (ADC steps)")
axes[2, 0].set_ylabel("Envelope (ADC steps)")
handles, labels = axes[2, 0].get_legend_handles_labels()
unique = dict(zip(labels, handles)) # one entry per label (a key line is drawn on every axis)
fig.legend(unique.values(), unique.keys(), loc="outside lower center", ncol=4) # below the plots, clear of the traces
save(fig, "t1_keystrokes")


# --- ZOOM: LIVE RUN monitor13 (Figure 11), the signals typing_monitor.py computed in real time ---
fig, axes = plt.subplots(3, 2, sharex="col", figsize=(7, 5.4), layout="constrained")
t = np.arange(len(live)) / FS
for col, (title, t0, t1) in enumerate([("Live, slower typing (monitor13, ~35 WPM)", 15.2, 16.4),
                                       ("Live, faster typing (monitor13, ~75 WPM)", 39.3, 40.5)]):
    shown = (t >= t0) & (t <= t1)
    clicks = t[shown][live[shown, 3] > 0]
    axes[0, col].plot(t[shown], live[shown, 0], linewidth=0.8)
    axes[0, col].set_title(title)
    axes[1, col].plot(t[shown], live[shown, 1], linewidth=0.8, color="tab:orange")
    axes[2, col].plot(t[shown], live[shown, 2], linewidth=1.0, color="tab:green", label="envelope")
    axes[2, col].axhline(THRESHOLD, color="tab:red", linewidth=0.9, linestyle="--", label="threshold")
    axes[2, col].plot(clicks, np.full(len(clicks), 1.12 * np.max(live[shown, 2])), "kv", markersize=4, label="detected click")
    axes[2, col].set_xlabel("Time (s)")
axes[0, 0].set_ylabel("Raw (ADC steps)")
axes[1, 0].set_ylabel("Band-pass (ADC steps)")
axes[2, 0].set_ylabel("Envelope (ADC steps)")
handles, labels = axes[2, 0].get_legend_handles_labels()
fig.legend(handles, labels, loc="outside lower center", ncol=3)
save(fig, "t4_live")
plt.show()
