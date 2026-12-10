# Task 3/4 - real-time typing monitor: raw and band-passed piezo signal, typing speed level, callback timing
# based on Bernd's pyFirmata2 example realtime_1kHz_scope.py (pyqtgraph)

import test_iir # unit tests run first: a failing test stops the program here
import time
from collections import deque
import numpy as np
import pyqtgraph as pg
from pyqtgraph.Qt import QtCore, QtWidgets
from pyfirmata2 import Arduino
from filter_design import FS, LOW, HIGH
from typing_speed import TypingSpeed, THRESHOLD, level

PORT = Arduino.AUTODETECT
samplingRate = 1000 # requested (Hz); the board delivers FS (~1004.5 Hz)
N_PLOT = 2000 # samples on screen (~2 s)
T_AXIS = np.arange(N_PLOT) / FS # time axis of the plots (s), computed once

class QtPanningPlot:
    def __init__(self, layout, title, yrange):
        self.pw = pg.PlotWidget(title=title)
        layout.addWidget(self.pw)
        self.pw.setYRange(*yrange)
        self.pw.setXRange(0, N_PLOT / FS)
        self.plt = self.pw.plot()
        self.data = deque(maxlen=N_PLOT) # keeps only the last N_PLOT samples: no slicing when drawing
        self.timer = QtCore.QTimer()
        self.timer.timeout.connect(self.update)
        self.timer.start(100) # redraw every 100 ms, outside the callback
    def update(self):
        y = np.array(self.data.copy()) # snapshot (copy is atomic): the callback keeps appending while we draw
        if len(y):
            self.plt.setData(x=T_AXIS[:len(y)], y=y)
    def addData(self, d):
        self.data.append(d)

app = pg.mkQApp()
mw = QtWidgets.QMainWindow()
mw.setWindowTitle("Typing monitor")
mw.resize(800, 800)
cw = QtWidgets.QWidget()
mw.setCentralWidget(cw)
l = QtWidgets.QVBoxLayout()
cw.setLayout(l)
speedLabel = QtWidgets.QLabel()
speedLabel.setStyleSheet("font-size: 32pt")
l.addWidget(speedLabel)
statusLabel = QtWidgets.QLabel("Waiting for samples...")
l.addWidget(statusLabel)
rawPlot = QtPanningPlot(l, "Raw (ADC steps)", (0, 1023))
filteredPlot = QtPanningPlot(l, f"Band-pass {LOW}-{HIGH} Hz (ADC steps), dotted: detection threshold", (-400, 400))
for limit in (THRESHOLD, -THRESHOLD):
    filteredPlot.pw.addItem(pg.InfiniteLine(limit, angle=0, pen=pg.mkPen("r", style=QtCore.Qt.PenStyle.DotLine)))
monitor = TypingSpeed() # our band-pass, click detector and rate low-pass

# Task 3: the callback counts its samples and times itself; the status timer reads and resets the counts
samples = 0 # samples received since the last status update
overruns = 0 # callbacks slower than the sampling interval since the last status update
slowest = 0.0 # slowest callback since the last status update (s)

# called for every new sample from the Arduino
def callBack(data):
    global samples, overruns, slowest
    start = time.perf_counter()
    samples += 1
    if data > 1 or round(data * 1023) == 512: # glitches (see record.py): drop the sample
        return
    x = data * 1023 # ADC steps
    y, click = monitor.process(x)
    rawPlot.addData(x)
    filteredPlot.addData(y)
    duration = time.perf_counter() - start
    if duration > slowest:
        slowest = duration
    if duration > 1 / FS:
        overruns += 1

# every 0.5 s, outside the callback: typing speed level, live sampling rate and warnings
def updateStatus():
    global samples, overruns, slowest, last
    now = time.perf_counter()
    fs = samples / (now - last)
    speedLabel.setText(f"{level(monitor.wpm)} ({monitor.wpm:.0f} WPM)")
    warning = ""
    if overruns:
        warning += f" WARNING: {overruns} callbacks slower than the sampling interval."
    if abs(fs - FS) > 0.05 * FS: # samples arrive in USB bursts, so fs over 0.5 s jitters by a few %
        warning += f" WARNING: sampling rate is more than 5% off the {FS} Hz the filters were designed for."
    statusLabel.setText(f"fs {fs:.1f} Hz, slowest callback {slowest * 1e6:.0f} us of {1e6 / FS:.0f} us.{warning}")
    statusLabel.setStyleSheet("color: red" if warning else "")
    if warning:
        print(warning)
    samples, overruns, slowest, last = 0, 0, 0.0, now

statusTimer = QtCore.QTimer()
statusTimer.timeout.connect(updateStatus)
statusTimer.start(500)

board = Arduino(PORT)
board.samplingOn(1000 / samplingRate)
board.analog[0].register_callback(callBack)
board.analog[0].enable_reporting()
last = time.perf_counter() # start of the first status period
mw.show()
pg.exec()
board.exit() # closes the serial port
print("Finished")
