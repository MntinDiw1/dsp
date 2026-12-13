# Task 3/4 - real-time typing monitor: raw, band-pass, leaky envelope + static threshold, WPM level, callback timing
# based on Bernd's pyFirmata2 example realtime_1kHz_scope.py (pyqtgraph)

import test_iir # unit tests run first: a failing test stops the program here
import sys
import time
from collections import deque
import numpy as np
import matplotlib.pyplot as plt # plots the saved run after the window closes
import pyqtgraph as pg
from pyqtgraph.Qt import QtCore, QtWidgets
from pyfirmata2 import Arduino
from filter_design import FS, LOW, HIGH, ENV_FC, BASE_DIR
from typing_speed import TypingSpeed, THRESHOLD, level, plot_run
from saveSVGPDF import save_fig # TODO (PRE-SUBMISSION): strip saveSVGPDF import/calls and remove saveSVGPDF.py


PORT = Arduino.AUTODETECT
samplingRate = 1000 # requested (Hz); the board delivers FS (~1004.5 Hz)
N_PLOT = 2000 # samples on screen (~2 s)
T_AXIS = np.arange(N_PLOT) / FS # time axis of the plots (s), computed once
T_SAMPLE = 1.0 / FS # sampling interval (s): time budget of one callback


# --- PLOTS ---
class QtPanningPlot:
    def __init__(self, layout, title, yrange, pens=("w",)):
        self.pw = pg.PlotWidget(title=title)
        self.pw.setFocusPolicy(QtCore.Qt.FocusPolicy.NoFocus) # key presses go to the window, which counts them
        layout.addWidget(self.pw)
        self.pw.setYRange(*yrange)
        self.pw.setXRange(0, N_PLOT / FS)
        self.curves = [self.pw.plot(pen=pen) for pen in pens]
        self.buffers = [deque(maxlen=N_PLOT) for _ in pens] # O(1) append, no slicing when drawing
        self.timer = QtCore.QTimer()
        self.timer.timeout.connect(self.update)
        self.timer.start(100) # redraw every 100 ms, outside the callback

    def update(self):
        for curve, buf in zip(self.curves, self.buffers):
            y = np.array(buf.copy()) # atomic snapshot while the callback keeps appending
            if len(y):
                curve.setData(x=T_AXIS[:len(y)], y=y)

    def addData(self, *values):
        for buf, v in zip(self.buffers, values):
            buf.append(v)


# counts the keys typed into this window (the auto-repeat of a held key is ignored)
class MonitorWindow(QtWidgets.QMainWindow):
    def keyPressEvent(self, event):
        global typed
        if not event.isAutoRepeat():
            typed += 1


# --- WINDOW ---
app = pg.mkQApp()
mw = MonitorWindow()
mw.setWindowTitle("Typing monitor")
mw.resize(850, 860)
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
filteredPlot = QtPanningPlot(l, f"Band-pass {LOW}-{HIGH} Hz (ADC steps)", (-400, 400))
envelopePlot = QtPanningPlot(l, f"Leaky envelope ({ENV_FC:g} Hz, white) and static threshold ({THRESHOLD:g}, red dashed)", (0, 200))
envelopePlot.pw.addItem(pg.InfiniteLine(THRESHOLD, angle=0, pen=pg.mkPen("r", width=1.5, style=QtCore.Qt.PenStyle.DashLine)))


# --- CALLBACK ---
monitor = TypingSpeed() # band-pass, leaky envelope, static threshold, and rate low-pass
LED_TIME = int(0.15 * FS) # samples the on-board LED stays on after a click (~150 ms)
ledCountdown = 0
session = [] # raw, band-pass, envelope, click, WPM (saved on window close)
detected = 0.0 # keystrokes detected since start (0.5 per click)
typed = 0 # keys typed into the window since start

# Task 3: callback counts and times itself; status timer checks the counts outside the callback
samples = 0
overruns = 0
slowest = 0.0
prev_x = None # last valid sample in ADC steps (causal sample-and-hold on glitches)

# called once per sample from the Arduino
def callBack(data):
    global samples, overruns, slowest, ledCountdown, detected, prev_x
    start = time.perf_counter()
    samples += 1
    x = data * 1023.0 # ADC steps
    if data > 1.0 or (round(x) == 512 and prev_x is not None and abs(x - prev_x) > 20): # serial glitches: hold last valid sample
        if prev_x is None:
            return
        x = prev_x
    else:
        prev_x = x

    y, env, click = monitor.process(x)
    session.append((x, y, env, click, monitor.wpm))
    rawPlot.addData(x)
    filteredPlot.addData(y)
    envelopePlot.addData(env)

    if click:
        detected += click
        if not ledCountdown: # only write over serial on state changes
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
# every 0.5 s, outside the callback: typing speed level, score, sampling rate, backlog and warnings
# fs counts the samples that arrived (processed + waiting in the serial buffer): a slow callback shows as overruns and backlog
def updateStatus():
    global overruns, slowest, last, lastArrived
    if not board.sp or not board.sp.is_open:
        return
    try:
        queued = board.sp.in_waiting // 3 # 3 bytes per Firmata analog sample
    except OSError:
        statusLabel.setText("WARNING: serial connection lost.")
        statusLabel.setStyleSheet("color: red")
        statusTimer.stop()
        return
    now = time.perf_counter()
    arrived = samples + queued
    fs = (arrived - lastArrived) / (now - last)
    speedLabel.setText(f"{level(monitor.wpm)} (~{monitor.wpm:.0f} WPM)")
    if typed:
        scoreLabel.setText(f"Keystrokes: {detected:.1f} detected / {typed} typed ({100 * detected / typed:.0f}%)")

    warning = ""
    if overruns:
        warning += f" WARNING: {overruns} callbacks slower than the sampling interval."
    if lastArrived and abs(fs - FS) > 0.05 * FS: # allow small USB packet jitter over 0.5 s (skip first startup tick)
        warning += f" WARNING: sampling rate is more than 5% off the {FS} Hz the filters were designed for."
    if queued > 0.1 * FS: # >0.1 s waiting in serial buffer
        warning += f" WARNING: processing is falling behind ({queued} samples waiting)."

    statusLabel.setText(f"fs {fs:.1f} Hz, slowest callback {slowest * 1e6:.0f} us of {T_SAMPLE * 1e6:.0f} us, "
                        f"backlog {queued} samples.{warning}")
    statusLabel.setStyleSheet("color: red" if warning else "")
    if warning:
        print(warning)
    overruns, slowest, last, lastArrived = 0, 0.0, now, arrived


# every 50 ms: one flash per detected keystroke (at the first of its two clicks), queued so none is skipped
def updateFlash():
    global flashed, flashOn
    if flashOn:
        flash.setStyleSheet(FLASH_OFF)
        flashOn = False
    elif int(detected + 0.5) > flashed:
        flash.setStyleSheet(FLASH_ON)
        flashOn = True
        flashed += 1


# --- START ---
try:
    board = Arduino(PORT)
except Exception as error: # no board found or the port is busy
    sys.unraisablehook = lambda unraisable: None # pyfirmata2 fails again when it deletes the board that never connected
    sys.exit(f"Arduino not found ({error}): the live monitor needs the board with cpp/StandardFirmata")
led = board.digital[13] # on-board LED (LED_BUILTIN on the Nano Every)
board.samplingOn(1000 // samplingRate)
board.analog[0].register_callback(callBack)
board.analog[0].enable_reporting()
last, lastArrived = time.perf_counter(), 0

statusTimer = QtCore.QTimer()
statusTimer.timeout.connect(updateStatus)
statusTimer.start(500)
flashed, flashOn = 0, False # keystrokes shown by the green circle, circle lit
flashTimer = QtCore.QTimer()
flashTimer.timeout.connect(updateFlash)
flashTimer.start(50)

mw.show()
pg.exec()
for timer in (statusTimer, flashTimer, rawPlot.timer, filteredPlot.timer, envelopePlot.timer):
    timer.stop() # stop Qt timers before closing serial and entering plt.show()
board.exit() # close the serial port


# --- SAVE AND PLOT THE RUN ---
if session:
    runs = BASE_DIR / "data" / "monitor"
    runs.mkdir(parents=True, exist_ok=True)
    n = 1
    while (runs / f"monitor{n}.tsv").exists():
        n += 1

    out = np.array(session).reshape(-1, 5)
    np.savetxt(runs / f"monitor{n}.tsv", out, fmt="%.4f",
               header=f"fs = {FS} Hz, {detected:.1f} keystrokes detected, {typed} typed\n"
                      "columns: raw, band-pass, envelope (ADC steps), click (0.5 keystrokes), WPM")
    print(f"Saved monitor{n}: {len(out)} samples, {detected:.1f} keystrokes detected, {typed} typed")

    plot_run(out, f"monitor{n}")
    save_fig(plt.gcf(), f"t4_monitor{n}")
    plt.show()

