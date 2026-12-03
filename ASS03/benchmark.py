# Task 2 - benchmark: time per sample of different coding approaches for the 2nd order section

import time
import numpy as np
import matplotlib.pyplot as plt
from scipy import signal
from iir_filter import IIR2filter

FS = 1000 # sampling rate (Hz)
SOS = signal.butter(4, [10, 200], 'bandpass', fs=FS, output='sos') # example chain: 4 sections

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

# filter x through the chain, one sample at a time, returns (seconds per sample, output)
def run(section_class, x):
    sections = [section_class(row[:3], row[3:]) for row in SOS]
    y = []
    t0 = time.perf_counter()
    for v in x:
        for section in sections:
            v = section.dofilter(v)
        y.append(v)
    return (time.perf_counter() - t0) / len(x), y

approaches = {"DF II, floats (ours)": IIR2filter, "DF II, numpy scalars": IIR2filterNumpy,
              "DF II, indexed arrays (notes)": IIR2filterIndexed, "DF I, floats": IIR2filterDF1}
x = np.random.default_rng(0).standard_normal(20000).tolist() # python floats, like pyFirmata2 samples
y_ours = run(IIR2filter, x)[1]
times = []
for name, section_class in approaches.items():
    times.append(min(run(section_class, x)[0] for _ in range(5)) * 1e6) # best of 5 runs (us)
    same = np.allclose(run(section_class, x)[1], y_ours)
    print(f"{name}: {times[-1]:.2f} us per sample, identical: {same}")

plt.barh(list(approaches), times)
plt.xlabel(f"Time per sample through {len(SOS)} sections (us)")
plt.tight_layout()
plt.show()
