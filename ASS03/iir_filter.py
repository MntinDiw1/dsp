# Task 2 - IIR filter: a chain of 2nd order sections, one sample in, one sample out
# Direct form II - two accumulators share one delay line, so floating point only

# 2nd order: b = [b0, b1, b2], a = [a0, a1, a2] (normalised by a0)
# 1st order: b2 = a2 = 0, so the 2nd delay line is unused

# 2nd order section: any response (low, high, band-pass, notch) set by b and a
class IIR2filter:
    __slots__ = ("b0", "b1", "b2", "a1", "a2", "buffer1", "buffer2")

    def __init__(self, b, a):
        a0 = float(a[0])
        self.b0, self.b1, self.b2 = float(b[0]) / a0, float(b[1]) / a0, float(b[2]) / a0 # floats are faster than numpy scalars
        self.a1, self.a2 = float(a[1]) / a0, float(a[2]) / a0
        self.buffer1 = 0.0
        self.buffer2 = 0.0

    def dofilter(self, x):
        acc_input = x - self.buffer1 * self.a1 - self.buffer2 * self.a2 # poles
        acc_output = acc_input * self.b0 + self.buffer1 * self.b1 + self.buffer2 * self.b2 # zeros
        self.buffer2 = self.buffer1 # shift the delay line
        self.buffer1 = acc_input
        return acc_output


# chain of 2nd order sections: one row [b0, b1, b2, a0, a1, a2] per section.
class IIRfilter:
    __slots__ = ("sections",)

    def __init__(self, sos):
        self.sections = [IIR2filter(row[:3], row[3:]) for row in sos]

    def dofilter(self, x):
        for section in self.sections:
            x = section.dofilter(x) # each section's output is the next section's input
        return x
