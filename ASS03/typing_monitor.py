# Task 3/4 - real-time typing monitor: raw and band-passed piezo signal at ~1 kHz
# based on Bernd's pyFirmata2 example realtime_1kHz_scope.py (pyqtgraph)

import test_iir # unit tests run first: a failing test stops the program here
from collections import deque
from time import perf_counter
import numpy as np
import pyqtgraph as pg
from pyqtgraph.Qt import QtCore, QtWidgets
from pyfirmata2 import Arduino
from iir_filter import IIRfilter
from filter_design import FS, LOW, HIGH, SOS

PORT = Arduino.AUTODETECT
samplingRate = 1000 # requested (Hz); the board delivers FS (~1004.5 Hz)
TS = 1.0 / FS # sampling interval (s)
TS_US = TS * 1e6
N_PLOT = 2000 # samples on screen (~2 s)
T_AXIS = np.arange(N_PLOT) / FS # precomputed time axis (s), reused every redraw

class QtPanningPlot:
    def __init__(self, layout, title, yrange):
        self.pw = pg.PlotWidget(title=title)
        layout.addWidget(self.pw)
        self.pw.setYRange(*yrange)
        self.pw.setXRange(0, N_PLOT / FS)
        self.plt = self.pw.plot()
        self.data = deque(maxlen=N_PLOT) # bounded O(1) buffer: no slicing or reallocs
    def update(self):
        snap = self.data.copy() # atomic snapshot under the GIL
        if snap:
            y = np.fromiter(snap, float, count=len(snap))
            self.plt.setData(x=T_AXIS[:len(y)], y=y)

app = pg.mkQApp()
mw = QtWidgets.QMainWindow()
mw.setWindowTitle("Typing monitor")
mw.resize(800, 800)
cw = QtWidgets.QWidget()
mw.setCentralWidget(cw)
l = QtWidgets.QVBoxLayout()
cw.setLayout(l)
status = QtWidgets.QLabel("Waiting for samples...")
l.addWidget(status)
rawPlot = QtPanningPlot(l, "Raw (fraction of VREF)", (0, 1))
filteredPlot = QtPanningPlot(l, f"Band-pass {LOW}-{HIGH} Hz", (-0.5, 0.5))
bandpass = IIRfilter(SOS) # our chain of 2nd order sections

# pre-bind hot-path callables to avoid attribute lookups in the 1 kHz callback
raw_add = rawPlot.data.append
filt_add = filteredPlot.data.append
bp_filter = bandpass.dofilter

cb_max = 0.0
overruns = 0
n_samples = 0

# called for every new sample from the Arduino
def callBack(data):
    global cb_max, overruns, n_samples
    t0 = perf_counter()
    if data > 1 or round(data * 1023) == 512: # glitches (see record.py): drop the sample
        return
    raw_add(data)
    filt_add(bp_filter(data))
    dt = perf_counter() - t0
    if dt > cb_max:
        cb_max = dt
    if dt > TS:
        overruns += 1
    n_samples += 1

prev_n, prev_overruns, prev_t = 0, 0, 0.0
in_warning = None

def check_timing():
    global cb_max, prev_n, prev_overruns, prev_t, in_warning
    now = perf_counter()
    n, ov = n_samples, overruns # snapshot counters once to avoid race with callBack
    dt_win = now - prev_t
    if n == 0 or dt_win <= 0:
        prev_t = now
        return
    fs_live = (n - prev_n) / dt_win
    peak, cb_max = cb_max, 0.0
    peak_us = peak * 1e6
    new_overruns = ov - prev_overruns
    had_prev = prev_n > 0
    prev_n, prev_overruns, prev_t = n, ov, now

    rate_drift = had_prev and abs(fs_live - FS) > 0.05 * FS
    warn = new_overruns > 0 or rate_drift
    if warn:
        reason = "overrun & rate drift" if (new_overruns and rate_drift) else ("overrun" if new_overruns else "rate drift")
        msg = f"WARNING ({reason}): peak={peak_us:.1f} us / {TS_US:.0f} us | fs={fs_live:.1f} Hz | overruns={ov}"
        print(msg)
    else:
        msg = f"OK | callback peak: {peak_us:.1f} us / {TS_US:.0f} us | fs: {fs_live:.1f} Hz | overruns: {ov}"
    if warn != in_warning:
        status.setStyleSheet("color: red; font-weight: bold;" if warn else "color: green;")
        in_warning = warn
    status.setText(msg)

def update_plots():
    rawPlot.update()
    filteredPlot.update()

plot_timer = QtCore.QTimer()
plot_timer.timeout.connect(update_plots)
status_timer = QtCore.QTimer()
status_timer.timeout.connect(check_timing)

board = Arduino(PORT)
board.samplingOn(1000 // samplingRate)
board.analog[0].register_callback(callBack)
board.analog[0].enable_reporting()
prev_t = perf_counter()
plot_timer.start(100) # redraw both plots together every 100 ms, outside the callback
status_timer.start(500)
mw.show()
pg.exec()
board.exit() # closes the serial port
print("Finished")
