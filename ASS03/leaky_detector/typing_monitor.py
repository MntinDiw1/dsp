# Task 3/4 - real-time typing monitor: dynamic-threshold leaky detector vs fixed band-pass hold-off in parallel
# based on Bernd's pyFirmata2 example realtime_1kHz_scope.py (pyqtgraph)

from pathlib import Path
import importlib.util
import sys
import time
from collections import deque
import numpy as np
import matplotlib.pyplot as plt
import pyqtgraph as pg
from pyqtgraph.Qt import QtCore, QtWidgets
from pyfirmata2 import Arduino

ASS03_DIR = Path(__file__).resolve().parent.parent
sys.path.append(str(ASS03_DIR)) # import test_iir, filter_design, saveSVGPDF from ASS03
import test_iir # unit tests run first: a failing test stops the program here
from filter_design import FS, LOW, HIGH, BASE_DIR
from typing_speed import TypingSpeed, ENV_FC, FLOOR, level, plot_run
from saveSVGPDF import save_fig

# load the fixed band-pass hold-off detector from ASS03/typing_speed.py to run in parallel
spec = importlib.util.spec_from_file_location("holdoff", ASS03_DIR / "typing_speed.py")
holdoff = importlib.util.module_from_spec(spec)
spec.loader.exec_module(holdoff)


PORT = Arduino.AUTODETECT
samplingRate = 1000 # requested (Hz); the board delivers FS (~1004.5 Hz)
N_PLOT = 2000 # samples on screen (~2 s)
T_AXIS = np.arange(N_PLOT) / FS # time axis of the plots (s), computed once
T_SAMPLE = 1 / FS # sampling interval (s): the time budget of one callback


# --- PLOTS ---
class QtPanningPlot:
    def __init__(self, layout, title, yrange, pens=("w",)):
        self.pw = pg.PlotWidget(title=title)
        self.pw.setFocusPolicy(QtCore.Qt.FocusPolicy.NoFocus) # keep keyboard focus on the main window
        layout.addWidget(self.pw)
        self.pw.setYRange(*yrange)
        self.pw.setXRange(0, N_PLOT / FS)
        self.curves = [self.pw.plot(pen=pen) for pen in pens]
        self.buffers = [deque(maxlen=N_PLOT) for _ in pens] # keeps only the last N_PLOT samples: no slicing when drawing
        self.timer = QtCore.QTimer()
        self.timer.timeout.connect(self.update)
        self.timer.start(100) # redraw every 100 ms, outside the callback

    def update(self):
        for curve, buf in zip(self.curves, self.buffers):
            y = np.array(buf.copy()) # snapshot (copy is atomic): the callback keeps appending while we draw
            if len(y):
                curve.setData(x=T_AXIS[:len(y)], y=y)

    def addData(self, *values):
        for buf, v in zip(self.buffers, values):
            buf.append(v)


# counts and logs every physical key press while the window is active (ignores key-repeat while held down)
class MonitorWindow(QtWidgets.QMainWindow):
    def keyPressEvent(self, event):
        global typedKeys
        if not event.isAutoRepeat():
            typedKeys += 1
            text = event.text()
            key = "space" if text == " " else (text if text.isprintable() and text else f"key_{event.key()}")
            keyLog.append((len(session), key)) # sample index in session when the key was pressed
        super().keyPressEvent(event)


def formatScore(detected, typed):
    if not typed:
        return f"{detected:.1f} / 0"
    err = detected - typed
    pct = 100.0 * detected / typed
    return f"{detected:.1f} / {typed} ({pct:.0f}%, {err:+.1f})"


def resetScores():
    global typedKeys, dynKeys, hoKeys
    typedKeys, dynKeys, hoKeys = 0, 0.0, 0.0


# --- WINDOW ---
app = pg.mkQApp()
mw = MonitorWindow()
mw.setFocusPolicy(QtCore.Qt.FocusPolicy.StrongFocus)
mw.setWindowTitle("Typing monitor: Dynamic threshold vs Band-pass hold-off")
mw.resize(900, 860)
cw = QtWidgets.QWidget()
mw.setCentralWidget(cw)
l = QtWidgets.QVBoxLayout()
cw.setLayout(l)

headerRow = QtWidgets.QHBoxLayout()
scoreCol = QtWidgets.QVBoxLayout()
dynLabel = QtWidgets.QLabel("Dynamic:  slow (~0 WPM)  |  Score: 0.0 / 0")
dynLabel.setStyleSheet("font-size: 20pt; font-weight: bold")
hoLabel = QtWidgets.QLabel("Hold-off: slow (~0 WPM)  |  Score: 0.0 / 0")
hoLabel.setStyleSheet("font-size: 20pt")
scoreCol.addWidget(dynLabel)
scoreCol.addWidget(hoLabel)
headerRow.addLayout(scoreCol, stretch=1)

resetBtn = QtWidgets.QPushButton("Reset scores")
resetBtn.setFocusPolicy(QtCore.Qt.FocusPolicy.NoFocus) # Spacebar while typing must not click this button
resetBtn.clicked.connect(resetScores)
headerRow.addWidget(resetBtn)
l.addLayout(headerRow)

statusLabel = QtWidgets.QLabel("Waiting for samples... (click window and type to track live detected/typed score)")
l.addWidget(statusLabel)

rawPlot = QtPanningPlot(l, "Raw (ADC steps)", (0, 1023))
filteredPlot = QtPanningPlot(l, f"Band-pass {LOW}-{HIGH} Hz (ADC steps), dotted: hold-off threshold (+/-{holdoff.THRESHOLD})", (-400, 400))
for limit in (holdoff.THRESHOLD, -holdoff.THRESHOLD):
    filteredPlot.pw.addItem(pg.InfiniteLine(limit, angle=0, pen=pg.mkPen("r", style=QtCore.Qt.PenStyle.DotLine)))

envelopePlot = QtPanningPlot(
    l,
    f"Leaky envelope ({ENV_FC} Hz, white) and dynamic threshold (red), dotted: idle floor ({FLOOR:g})",
    (0, 200),
    pens=("w", pg.mkPen("r", width=1.5)),
)
envelopePlot.pw.addItem(pg.InfiniteLine(FLOOR, angle=0, pen=pg.mkPen("y", style=QtCore.Qt.PenStyle.DotLine)))


# --- CALLBACK ---
monitor = TypingSpeed() # dynamic-threshold leaky envelope detector
hoMonitor = holdoff.TypingSpeed() # fixed band-pass hold-off detector (running in parallel)
typedKeys = 0 # physical key presses logged by Qt while this window is focused
dynKeys = 0.0 # cumulative keystrokes detected by dynamic threshold (0.5 per click)
hoKeys = 0.0 # cumulative keystrokes detected by fixed hold-off (0.5 per click)
keyLog = [] # (sample_index, key) for every physical key press across the saved session

LED_TIME = int(0.15 * FS) # samples the on-board LED stays on after a click: covers both clicks of a key (~100 ms apart)
ledCountdown = 0 # samples until the LED turns off
session = [] # every sample of the run: raw, band-pass, envelope, threshold, click, WPM (saved on window close)

# Task 3: the callback counts its samples and times itself; the status timer reads the counts
samples = 0 # samples that reached the callback since the start
overruns = 0 # callbacks slower than the sampling interval since the last status update
slowest = 0.0 # slowest callback since the last status update (s)

# called for every new sample from the Arduino
def callBack(data):
    global samples, overruns, slowest, ledCountdown, dynKeys, hoKeys
    start = time.perf_counter()
    samples += 1
    if data > 1 or round(data * 1023) == 512: # glitches (see record.py): drop the sample
        return

    x = data * 1023 # ADC steps
    y, env, thr, click = monitor.process(x)
    _, hoClick = hoMonitor.process(x) # parallel band-pass-only hold-off detector
    dynKeys += click
    hoKeys += hoClick

    session.append((x, y, env, thr, click, monitor.wpm))
    rawPlot.addData(x)
    filteredPlot.addData(y)
    envelopePlot.addData(env, thr)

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
# every 0.5 s, outside the callback: live detected/typed scores, typing speed levels, sampling rate and warnings
# fs counts every sample that arrived at the PC (reached the callback or still waits in the serial buffer),
# so a slow callback shows up as overruns and backlog, not as a wrong sampling rate
def updateStatus():
    global overruns, slowest, last, lastArrived
    now = time.perf_counter()
    queued = board.sp.in_waiting // 3 # samples waiting in the serial buffer (3 bytes each)
    arrived = samples + queued
    fs = (arrived - lastArrived) / (now - last)

    dynLabel.setText(f"Dynamic:  {level(monitor.wpm):6s} (~{monitor.wpm:3.0f} WPM)  |  Score: {formatScore(dynKeys, typedKeys)}")
    hoLabel.setText(f"Hold-off: {level(hoMonitor.wpm):6s} (~{hoMonitor.wpm:3.0f} WPM)  |  Score: {formatScore(hoKeys, typedKeys)}")

    # highlight whichever detector is currently closer to the typed key count
    if typedKeys:
        dynErr, hoErr = abs(dynKeys - typedKeys), abs(hoKeys - typedKeys)
        dynLabel.setStyleSheet("font-size: 20pt; font-weight: bold; color: green" if dynErr <= hoErr else "font-size: 20pt; font-weight: bold")
        hoLabel.setStyleSheet("font-size: 20pt; color: green" if hoErr < dynErr else "font-size: 20pt")
    else:
        dynLabel.setStyleSheet("font-size: 20pt; font-weight: bold")
        hoLabel.setStyleSheet("font-size: 20pt")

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
print(f"Final score — Dynamic: {formatScore(dynKeys, typedKeys)} | Hold-off: {formatScore(hoKeys, typedKeys)}")

if session:
    runs = BASE_DIR / "leaky_detector" / "data" / "monitor" # live runs with the dynamic threshold detector
    runs.mkdir(parents=True, exist_ok=True)
    n = 1
    while (runs / f"monitor{n}.tsv").exists():
        n += 1

    out = np.array(session).reshape(-1, 6)
    key_lines = "\n".join(f"{i}\t{i / FS:.3f}\t{k}" for i, k in keyLog)
    header = (f"fs = {FS} Hz, columns: raw, band-pass, envelope, threshold (ADC steps), click (0.5 keystrokes), WPM\n"
              f"keys: sample index, time (s), key")
    if key_lines:
        header += "\n" + key_lines
    np.savetxt(runs / f"monitor{n}.tsv", out, fmt="%.4f", header=header)
    print(f"Saved monitor{n}: {len(out)} samples, {len(keyLog)} logged key presses")

    plot_run(out, f"monitor{n}")
    save_fig(plt.gcf(), f"leaky_monitor{n}")
    plt.show()
