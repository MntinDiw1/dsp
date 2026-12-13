# Task 2 - benchmark: time per sample of different coding approaches for the 2nd order section

import time
import numpy as np
import matplotlib.pyplot as plt
from iir_filter import IIR2filter
from filter_design import SOS # our band-pass: 4 sections
from saveSVGPDF import save_fig # TODO (PRE-SUBMISSION): strip saveSVGPDF import/calls and remove saveSVGPDF.py


# --- CODING APPROACHES ---
# DF II, our class without float(): coefficients stay numpy scalars
class IIR2filterNumpy(IIR2filter):
    def __init__(self, b, a):
        super().__init__(b, a)
        self.b0, self.b1, self.b2 = b[0], b[1], b[2]
        self.a1, self.a2 = a[1], a[2]

# DF II as in the lecture notes: coefficient arrays indexed every sample
class IIR2filterIndexed:
    def __init__(self, b, a):
        self.numerator = b
        self.denominator = a
        self.buffer1 = 0.0
        self.buffer2 = 0.0

    def dofilter(self, x):
        acc_input = x - self.buffer1 * self.denominator[1] - self.buffer2 * self.denominator[2]
        acc_output = acc_input * self.numerator[0] + self.buffer1 * self.numerator[1] + self.buffer2 * self.numerator[2]
        self.buffer2 = self.buffer1
        self.buffer1 = acc_input
        return acc_output

# the same with python float lists: indexing a numpy array returns numpy scalars, a list returns floats
class IIR2filterIndexedList(IIR2filterIndexed):
    def __init__(self, b, a):
        super().__init__(b.tolist(), a.tolist())

# DF I: one accumulator, two delay lines (input and output)
class IIR2filterDF1:
    def __init__(self, b, a):
        self.b0, self.b1, self.b2 = float(b[0]), float(b[1]), float(b[2])
        self.a1, self.a2 = float(a[1]), float(a[2])
        self.x1 = self.x2 = self.y1 = self.y2 = 0.0

    def dofilter(self, x):
        acc = x * self.b0 + self.x1 * self.b1 + self.x2 * self.b2 - self.y1 * self.a1 - self.y2 * self.a2
        self.x2 = self.x1 # shift both delay lines
        self.x1 = x
        self.y2 = self.y1
        self.y1 = acc
        return acc

# DF I, fixed point (notes): coefficients scaled up by 2^W, integer accumulator shifted back by W bits
W = 14 # largest coefficient magnitude is 2 (notes: 1.9 -> 2^14); python ints never overflow
HALF = 2**(W-1) # added before the shift: rounds instead of truncating (truncation always rounds down: an offset)
class IIR2filterInt:
    def __init__(self, b, a):
        self.b0, self.b1, self.b2 = round(b[0] * 2**W), round(b[1] * 2**W), round(b[2] * 2**W)
        self.a1, self.a2 = round(a[1] * 2**W), round(a[2] * 2**W)
        self.x1 = self.x2 = self.y1 = self.y2 = 0

    def dofilter(self, x):
        acc = x * self.b0 + self.x1 * self.b1 + self.x2 * self.b2 - self.y1 * self.a1 - self.y2 * self.a2
        y = (acc + HALF) >> W # back to the input's scale, rounded
        self.x2 = self.x1 # shift both delay lines
        self.x1 = x
        self.y2 = self.y1
        self.y1 = y
        return y


# --- BENCHMARK ---
# time filtering x one sample at a time through the chain (no list append inside the timed loop)
def time_run(section_class, x):
    sections = [section_class(row[:3], row[3:]) for row in SOS]
    t0 = time.perf_counter()
    for v in x:
        for section in sections:
            v = section.dofilter(v)
    return (time.perf_counter() - t0) / len(x)

# filter x once and keep the output to check numerical difference against our class
def run_output(section_class, x):
    sections = [section_class(row[:3], row[3:]) for row in SOS]
    y = []
    for v in x:
        for section in sections:
            v = section.dofilter(v)
        y.append(v)
    return y

approaches = {"DF II, floats (ours)": IIR2filter, "DF II, numpy scalars": IIR2filterNumpy,
              "DF II, indexed numpy arrays (notes)": IIR2filterIndexed, "DF II, indexed float lists": IIR2filterIndexedList,
              "DF I, floats": IIR2filterDF1, "DF I, fixed point ints (notes)": IIR2filterInt}
x = np.random.default_rng(0).integers(-2**15, 2**15, 20000).tolist() # 16 bit samples as python ints, as in the notes

times = []
y_ours = None
for name, section_class in approaches.items():
    times.append(min(time_run(section_class, x) for _ in range(5)) * 1e6) # best of 5 runs (us)
    y = run_output(section_class, x)
    if y_ours is None:
        y_ours = y
    error = np.max(np.abs(np.subtract(y, y_ours))) # rounding error of fixed point
    print(f"{name}: {times[-1]:.2f} us per sample, max difference to ours: {error:.2g}")


# --- PLOT ---
fig, ax = plt.subplots(figsize=(8, 4.0), layout="constrained")
bars = ax.barh(list(approaches), times)
ax.invert_yaxis()
ax.set_xlim(0, max(times) * 1.18)
for bar, t_us in zip(bars, times):
    ax.text(t_us + max(times) * 0.02, bar.get_y() + bar.get_height() / 2,
            f"{t_us:.2f} $\\mu$s", va="center", fontsize=8)
ax.set_title(f"IIR filter speed ({len(SOS)} second-order sections)")
ax.set_xlabel(f"Time per sample through {len(SOS)} sections ($\\mu$s)")
ax.grid(axis="y", visible=False)
save_fig(fig, "t2_benchmark")
plt.show()
