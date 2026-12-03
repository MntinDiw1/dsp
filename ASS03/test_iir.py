# Task 2 - test iir_filter.py: impulse response and frequency response (from Bernd's resonator video)

import numpy as np
import matplotlib.pyplot as plt
from iir_filter import IIR2filter

#STILL IN DEVELOPMENT

#T=1
f = 0.1
#Q factor
q = 10
si = complex(-np.pi*f/q,np.pi*f*np.sqrt(4-(1/(q**2))))
b0 = 1
b1 = -1
a1 = np.real(-(np.exp(si)+np.exp(np.conjugate(si)))) #eventhough complex part is very sall, should turn into real as may be trace
a2 = np.exp(2*np.real(si))

resonator = IIR2filter([b0, b1, 0], [1, a1, a2])

#impulse response test
x = np.zeros(100)
x[10] = 1
y = np.zeros(100)
for i in range(len(x)):
    y[i] = resonator.dofilter(x[i])

plt.plot(y)

#frequency response test
w = np.arange(0, np.pi, 0.01)
z = np.exp(1j*w)

H = (1-z**-1)/(1-(np.exp(si)+np.exp(np.conjugate(si)))*z**-1 + np.exp(2*np.real(si))*z**-2)

plt.figure()
plt.plot(w/(2*np.pi), np.abs(H))
plt.show()
