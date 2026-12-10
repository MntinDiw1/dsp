# Task 2 - unit tests for iir_filter.py, time and frequency domain
# the main program imports this file, so the tests always run before it starts

import numpy as np
from iir_filter import IIRfilter

# resonator (Bernd's matched z-transform video), T=1 so f is f/fs
f = 0.1
# Q factor
q = 10
si = complex(-np.pi*f/q, np.pi*f*np.sqrt(4-(1/(q**2))))
b0 = 1
b1 = -1
a1 = np.real(-(np.exp(si)+np.exp(np.conjugate(si)))) # eventhough complex part is very small, turn into real as may be trace
a2 = np.exp(2*np.real(si))


# --- UNIT TESTS ---

'''Note: these are test values, not keystroke filter design. Any choice works as long as:
1. 0 < f < 0.5
2. q > 0.5, so poles stay complex (q = 0.5 gives a double real pole)
3. ringing dies out in N samples'''

# filter x one sample at a time through a new chain (no memory left from other tests)
def response(sos, x):
    chain = IIRfilter(sos)
    return np.array([chain.dofilter(v) for v in x])

# 1. Arrange (setup inputs and conditions)
resonator = [b0, b1, 0, 1, a1, a2] # one SOS row [b0, b1, b2, a0, a1, a2]
first_order = [0.1, 0, 0, 1, -0.9, 0] # b2 = a2 = 0: y[n] = 0.1 x[n] + 0.9 y[n-1]
delay = [0, 0, 1, 1, 0, 0] # only b2: y[n] = x[n-2]
biquad_scaled = [1.0, -1.0, 0.5, 2.0, -1.6, 1.0] # general section with b2 != 0 and a0 = 2.0 != 1
biquad_unit = [0.5, -0.5, 0.25, 1.0, -0.8, 0.5] # same section normalised by a0
N = 1000 # long enough for the impulse responses to die out (pole radius 0.97)
impulse = np.zeros(N)
impulse[0] = 1
rng = np.random.default_rng(0) # fixed seed for reproducible linearity test
x1 = rng.standard_normal(N)
x2 = rng.standard_normal(N)
n = np.arange(N)
w = np.arange(0.01, np.pi, 0.01) # from just above DC: the resonator's zero at DC would be -inf dB
z = np.exp(1j*w)
h_expected = [1, -1 - a1, a1**2 - a2 + a1] # first 3 samples by hand from the difference equation
h_biquad_expected = [0.5, -0.1, -0.08] # first 3 samples of biquad_scaled by hand
H = (1-z**-1)/(1-(np.exp(si)+np.exp(np.conjugate(si)))*z**-1 + np.exp(2*np.real(si))*z**-2) # resonator
H_first_order = 0.1/(1 - 0.9*z**-1)
H_biquad = (1.0 - 1.0*z**-1 + 0.5*z**-2) / (2.0 - 1.6*z**-1 + 1.0*z**-2)

# 2. Act (call the function under test)
h = response([resonator], impulse)
h_first_order = response([first_order], impulse)
h_biquad = response([biquad_scaled], impulse)
h_biquad_unit = response([biquad_unit], impulse)
h_chain = response([resonator, first_order], impulse)
h_delay = response([delay], impulse)
y1 = response([resonator, first_order], x1)
y2 = response([resonator, first_order], x2)
y_sum = response([resonator, first_order], 2*x1 + 3*x2)
H_measured = np.array([np.sum(h * zk**-n) for zk in z]) # H(z) = sum of h[n] z^-n, at z = e^jw
H_biquad_measured = np.array([np.sum(h_biquad * zk**-n) for zk in z])
H_chain = np.array([np.sum(h_chain * zk**-n) for zk in z])

# 3. Assert (check that output matches expected output)
assert np.allclose(h[:3], h_expected), "time domain: impulse response is wrong"
assert np.allclose(H_measured, H), "frequency domain: response does not match H"
assert np.allclose(h_first_order, 0.1 * 0.9**n), "1st order section (b2 = a2 = 0): impulse response is wrong"
assert np.allclose(h_delay, np.roll(impulse, 2)), "b2: 2 sample delay (b = [0, 0, 1]) is wrong"
assert np.allclose(h_biquad[:3], h_biquad_expected), "general biquad (b2 != 0, a0 != 1): impulse response is wrong"
assert np.allclose(h_biquad, h_biquad_unit), "a0 normalisation: scaled section does not match unit-a0 section"
assert np.allclose(H_biquad_measured, H_biquad), "general biquad (b2 != 0, a0 != 1): frequency response is wrong"
assert np.allclose(H_chain, H * H_first_order), "chain: response is not the product of its sections"
assert np.allclose(y_sum, 2*y1 + 3*y2), "linearity: response to 2*x1 + 3*x2 is not 2*y1 + 3*y2"
assert np.allclose(h_chain[-10:], 0), "stability: impulse response does not die out"
print("unit tests passed")

# Plot (only when this file is run, not when it is imported)
if __name__ == "__main__":
    import matplotlib.pyplot as plt
    fig, (ax_time, ax_freq, ax_phase) = plt.subplots(3, 1, figsize=(10, 10), layout="constrained")
    ax_time.plot(h[:100], label="resonator")
    ax_time.plot(h_chain[:100], label="resonator + 1st order")
    ax_time.set_title("Impulse response")
    ax_time.set_xlabel("Sample n")
    ax_time.set_ylabel("h[n]")
    ax_time.legend()
    fn = w/(2*np.pi) # normalised frequency f/fs: 0.5 is Nyquist
    ax_freq.plot(fn, 20*np.log10(np.abs(H)), label="resonator, expected (formula)")
    ax_freq.plot(fn, 20*np.log10(np.abs(H_measured)), "--", label="resonator, measured (impulse response)")
    ax_freq.plot(fn, 20*np.log10(np.abs(H * H_first_order)), label="chain, expected (product of sections)")
    ax_freq.plot(fn, 20*np.log10(np.abs(H_chain)), "--", label="chain, measured (impulse response)")
    ax_freq.set_title("Frequency response")
    ax_freq.set_xlabel("Normalised frequency (f/fs)")
    ax_freq.set_ylabel("Gain (dB)")
    ax_freq.legend()
    ax_phase.plot(fn, np.angle(H, deg=True), label="resonator, expected")
    ax_phase.plot(fn, np.angle(H_measured, deg=True), "--", label="resonator, measured")
    ax_phase.plot(fn, np.angle(H * H_first_order, deg=True), label="chain, expected")
    ax_phase.plot(fn, np.angle(H_chain, deg=True), "--", label="chain, measured")
    ax_phase.set_title("Phase response")
    ax_phase.set_xlabel("Normalised frequency (f/fs)")
    ax_phase.set_ylabel("Phase (degrees)")
    ax_phase.legend()
    plt.show()
