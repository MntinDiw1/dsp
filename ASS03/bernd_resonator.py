# REFERENCE ONLY: Bernd's matched z-transform 2nd order resonator (video), mistakes corrected
# 1) IIR filter class (2nd order filter) 2) calculate the coefficients 3) impulse and frequency response

import numpy as np
import matplotlib.pyplot as plt

class IIR_filter:
    def __init__ (self, _b0, _b1, _a1, _a2):
        self.a1 = _a1
        self.a2 = _a2
        self.b0 = _b0
        self.b1 = _b1
        self.b2 = 0
        self.buffer1 = 0
        self.buffer2 = 0
    def filter(self, x):
        acc_input = x - self.buffer1 * self.a1 - self.buffer2 * self.a2
        acc_output = acc_input * self.b0 + self.buffer1 * self.b1 + self.buffer2 * self.b2
        self.buffer2 = self.buffer1
        self.buffer1 = acc_input
        return acc_output

#T=1
f = 0.1
#Q factor
q = 10
si = complex(-np.pi*f/q,np.pi*f*np.sqrt(4-(1/(q**2))))
b0 = 1
b1 = -1
a1 = np.real(-(np.exp(si)+np.exp(np.conjugate(si)))) #eventhough complex part is very sall, should turn into real as may be trace
a2 = np.exp(2*np.real(si))

resonator = IIR_filter(b0,b1,a1,a2)

#impulse response
x = np.zeros(100)
x[10] = 1
y = np.zeros(100)
for i in range(len(x)):
    y[i] = resonator.filter(x[i])

plt.plot(y)

#frequency response
w = np.arange(0, np.pi, 0.01)
z = np.exp(1j*w)

H = (1-z**-1)/(1-(np.exp(si)+np.exp(np.conjugate(si)))*z**-1 + np.exp(2*np.real(si))*z**-2)

plt.figure()
plt.plot(w/(2*np.pi), np.abs(H))
plt.show()
