# Task 3/4 - real-time typing monitor: raw and band-passed piezo signal, typing speed level, keystroke score, callback timing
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
from typing_speed import TypingSpeed, THRESHOLD, level, plot_run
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
        self.pw.setFocusPolicy(QtCore.Qt.FocusPolicy.NoFocus) # key presses go to the window, which counts them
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


# counts the keys typed while this window is active (a held key repeats: counted once)
class MonitorWindow(QtWidgets.QMainWindow):
    def keyPressEvent(self, event):
        global typed
        if not event.isAutoRepeat():
            typed += 1


# --- WINDOW ---
app = pg.mkQApp()
mw = MonitorWindow()
mw.setWindowTitle("Typing monitor")
mw.resize(800, 800)
cw = QtWidgets.QWidget()
mw.setCentralWidget(cw)
l = QtWidgets.QVBoxLayout()
cw.setLayout(l)

header = QtWidgets.QHBoxLayout()
l.addLayout(header)
speedLabel = QtWidgets.QLabel()
speedLabel.setStyleSheet("font-size: 32pt")
header.addWidget(speedLabel)
flash = QtWidgets.QLabel() # green circle: flashes at each detected keystroke
flash.setFixedSize(24, 24)
header.addWidget(flash, alignment=QtCore.Qt.AlignmentFlag.AlignTop | QtCore.Qt.AlignmentFlag.AlignRight)
FLASH_ON = "background: #00e000; border-radius: 12px"
FLASH_OFF = "background: #404040; border-radius: 12px"
flash.setStyleSheet(FLASH_OFF)

scoreLabel = QtWidgets.QLabel("Click this window and type: keystrokes detected / typed")
scoreLabel.setStyleSheet("font-size: 16pt")
l.addWidget(scoreLabel)
statusLabel = QtWidgets.QLabel("Waiting for samples...")
l.addWidget(statusLabel)

rawPlot = QtPanningPlot(l, "Raw (ADC steps)", (0, 1023))
filteredPlot = QtPanningPlot(l, f"Band-pass {LOW}-{HIGH} Hz (ADC steps), dotted: detection threshold", (-400, 400))
for limit in (THRESHOLD, -THRESHOLD):
    filteredPlot.pw.addItem(pg.InfiniteLine(limit, angle=0, pen=pg.mkPen("r", style=QtCore.Qt.PenStyle.DotLine)))


# --- CALLBACK ---
monitor = TypingSpeed() # our band-pass, click detector and rate low-pass
LED_TIME = int(0.15 * FS) # samples the on-board LED stays on after a click: covers both clicks of a key (~100 ms apart)
ledCountdown = 0 # samples until the LED turns off
session = [] # every sample of the run: raw, band-pass, click, WPM (saved and plotted when the window closes)
detected = 0.0 # keystrokes detected since the start (0.5 per click)
typed = 0 # keys typed into the window since the start

# Task 3: the callback counts its samples and times itself; the status timer reads the counts
samples = 0 # samples that reached the callback since the start
overruns = 0 # callbacks slower than the sampling interval since the last status update
slowest = 0.0 # slowest callback since the last status update (s)

# called for every new sample from the Arduino
def callBack(data):
    global samples, overruns, slowest, ledCountdown, detected
    start = time.perf_counter()
    samples += 1
    if data > 1 or round(data * 1023) == 512: # glitches (see record.py): drop the sample
        return

    x = data * 1023 # ADC steps
    y, click = monitor.process(x)
    session.append((x, y, click, monitor.wpm))
    rawPlot.addData(x)
    filteredPlot.addData(y)

    if click:
        detected += click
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
    if typed:
        scoreLabel.setText(f"Keystrokes: {detected:.1f} detected / {typed} typed ({100 * detected / typed:.0f}%)")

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


# every 50 ms: one flash per detected keystroke, one tick on and at least one off (the LED stays on at fast typing)
def updateFlash():
    global flashed, flashOn
    if flashOn:
        flash.setStyleSheet(FLASH_OFF)
        flashOn = False
    elif int(detected + 0.5) > flashed: # the first click of each key (key down) counts it
        flash.setStyleSheet(FLASH_ON)
        flashOn = True
        flashed += 1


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
flashed, flashOn = 0, False # keystrokes already flashed, circle state
flashTimer = QtCore.QTimer()
flashTimer.timeout.connect(updateFlash)
flashTimer.start(50)

mw.show()
pg.exec()
board.exit() # closes the serial port


# --- SAVE AND PLOT THE RUN ---
# save and plot the whole run, after the window has closed (nothing of this runs in the callback)
runs = BASE_DIR / "data" / "monitor" # live runs, apart from the reference recordings
runs.mkdir(parents=True, exist_ok=True)
n = 1
while (runs / f"monitor{n}.tsv").exists():
    n += 1

out = np.array(session).reshape(-1, 4)
np.savetxt(runs / f"monitor{n}.tsv", out, fmt="%.4f",
           header=f"fs = {FS} Hz, columns: raw, band-pass (ADC steps), click (0.5 keystrokes), WPM")
print(f"Saved monitor{n}: {len(out)} samples, {detected:.1f} keystrokes detected, {typed} typed")

plot_run(out, f"monitor{n}")
save_fig(plt.gcf(), f"t4_monitor{n}")
plt.show()
