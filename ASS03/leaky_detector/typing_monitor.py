# Task 3/4 - real-time typing monitor: raw and band-passed piezo signal, envelope, typing speed level, callback timing
# based on Bernd's pyFirmata2 example realtime_1kHz_scope.py (pyqtgraph)

import test_iir # unit tests run first: a failing test stops the program here
import time
from collections import deque
import numpy as np
import matplotlib.pyplot as plt
import pyqtgraph as pg
from pyqtgraph.Qt import QtCore, QtWidgets
from pyfirmata2 import Arduino
from filter_design import FS, LOW, HIGH, BASE_DIR
from typing_speed import TypingSpeed, TRIGGER, REARM, level, plot_run
from saveSVGPDF import save_fig


PORT = Arduino.AUTODETECT
samplingRate = 1000 # requested (Hz); the board delivers FS (~1004.5 Hz)
N_PLOT = 2000 # samples on screen (~2 s)
T_AXIS = np.arange(N_PLOT) / FS # time axis of the plots (s), computed once
T_SAMPLE = 1 / FS # sampling interval (s): the time budget of one callback


# --- PLOTS ---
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


# --- WINDOW ---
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
filteredPlot = QtPanningPlot(l, f"Band-pass {LOW}-{HIGH} Hz (ADC steps)", (-400, 400))
envelopePlot = QtPanningPlot(l, "Envelope (ADC steps), dotted: trigger, dashed: re-arm", (0, 200))
for limit, style in ((TRIGGER, QtCore.Qt.PenStyle.DotLine), (REARM, QtCore.Qt.PenStyle.DashLine)):
    envelopePlot.pw.addItem(pg.InfiniteLine(limit, angle=0, pen=pg.mkPen("r", style=style)))


# --- CALLBACK ---
monitor = TypingSpeed() # our band-pass, envelope, click detector and rate low-pass
LED_TIME = int(0.15 * FS) # samples the on-board LED stays on after a click: covers both clicks of a key (~100 ms apart)
ledCountdown = 0 # samples until the LED turns off
session = [] # every sample of the run: raw, band-pass, envelope, click, WPM (saved and plotted when the window closes)

# Task 3: the callback counts its samples and times itself; the status timer reads the counts
samples = 0 # samples that reached the callback since the start
overruns = 0 # callbacks slower than the sampling interval since the last status update
slowest = 0.0 # slowest callback since the last status update (s)

# called for every new sample from the Arduino
def callBack(data):
    global samples, overruns, slowest, ledCountdown
    start = time.perf_counter()
    samples += 1
    if data > 1 or round(data * 1023) == 512: # glitches (see record.py): drop the sample
        return

    x = data * 1023 # ADC steps
    y, env, click = monitor.process(x)
    session.append((x, y, env, click, monitor.wpm))
    rawPlot.addData(x)
    filteredPlot.addData(y)
    envelopePlot.addData(env)

    if click:
        if not ledCountdown: # only send a serial write when turning the LED on
            led.write(1)
        ledCountdown = LED_TIME
    elif ledCountdown:
        ledCountdown -= 1
        if not ledCountdown:
            led.write(0)

    duration = time.perf_counter() - start
    if duration > slowest:
        slowest = duration
    if duration > T_SAMPLE:
        overruns += 1


# --- STATUS ---
# every 0.5 s, outside the callback: typing speed level, sampling rate, backlog and warnings
# fs counts every sample that arrived at the PC (reached the callback or still waits in the serial buffer),
# so a slow callback shows up as overruns and backlog, not as a wrong sampling rate
def updateStatus():
    global overruns, slowest, last, lastArrived
    now = time.perf_counter()
    queued = board.sp.in_waiting // 3 # samples waiting in the serial buffer (3 bytes each)
    arrived = samples + queued
    fs = (arrived - lastArrived) / (now - last)
    speedLabel.setText(f"{level(monitor.wpm)} (~{monitor.wpm:.0f} WPM)") # the level is the output, the WPM is approximate

    warning = ""
    if overruns:
        warning += f" WARNING: {overruns} callbacks slower than the sampling interval."
    if abs(fs - FS) > 0.05 * FS: # USB delivers samples in packets, so fs over 0.5 s jitters a little
        warning += f" WARNING: sampling rate is more than 5% off the {FS} Hz the filters were designed for."
    if queued > 0.1 * FS: # more than 0.1 s of samples waiting: the whole pipeline is not keeping up
        warning += f" WARNING: processing is falling behind ({queued} samples waiting)."

    statusLabel.setText(f"fs {fs:.1f} Hz, slowest callback {slowest * 1e6:.0f} us of {T_SAMPLE * 1e6:.0f} us, "
                        f"backlog {queued} samples.{warning}")
    statusLabel.setStyleSheet("color: red" if warning else "")
    if warning:
        print(warning)
    overruns, slowest, last, lastArrived = 0, 0.0, now, arrived


# --- START ---
board = Arduino(PORT)
led = board.digital[13] # on-board LED (LED_BUILTIN on the Nano Every)
board.samplingOn(1000 // samplingRate)
board.analog[0].register_callback(callBack)
board.analog[0].enable_reporting()
last, lastArrived = time.perf_counter(), 0 # start of the first status period

statusTimer = QtCore.QTimer()
statusTimer.timeout.connect(updateStatus)
statusTimer.start(500)

mw.show()
pg.exec()
board.exit() # closes the serial port


# --- SAVE AND PLOT THE RUN ---
# save and plot the whole run, after the window has closed (nothing of this runs in the callback)
runs = BASE_DIR / "leaky_detector" / "data" / "monitor" # live runs with the envelope detector
runs.mkdir(parents=True, exist_ok=True)
n = 1
while (runs / f"monitor{n}.tsv").exists():
    n += 1

out = np.array(session).reshape(-1, 5)
np.savetxt(runs / f"monitor{n}.tsv", out, fmt="%.4f",
           header=f"fs = {FS} Hz, columns: raw, band-pass, envelope (ADC steps), click (0.5 keystrokes), WPM")
print(f"Saved monitor{n}: {len(out)} samples")

plot_run(out, f"monitor{n}")
save_fig(plt.gcf(), f"leaky_monitor{n}")
plt.show()
