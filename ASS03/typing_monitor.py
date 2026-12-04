# Task 3/4 - real-time typing monitor: raw and band-passed piezo signal at ~1 kHz
# based on Bernd's pyFirmata2 example realtime_1kHz_scope.py (pyqtgraph)

import test_iir # unit tests run first: a failing test stops the program here
import numpy as np
import pyqtgraph as pg
from pyqtgraph.Qt import QtCore, QtWidgets
from pyfirmata2 import Arduino
from iir_filter import IIRfilter
from filter_design import FS, LOW, HIGH, SOS

PORT = Arduino.AUTODETECT
samplingRate = 1000 # requested (Hz); the board delivers FS (~1004.5 Hz)
N_PLOT = 2000 # samples on screen (~2 s)

class QtPanningPlot:
    def __init__(self, layout, title, yrange):
        self.pw = pg.PlotWidget(title=title)
        layout.addWidget(self.pw)
        self.pw.setYRange(*yrange)
        self.pw.setXRange(0, N_PLOT / FS)
        self.plt = self.pw.plot()
        self.data = []
        self.timer = QtCore.QTimer()
        self.timer.timeout.connect(self.update)
        self.timer.start(100) # redraw every 100 ms, outside the callback
    def update(self):
        self.data = self.data[-N_PLOT:]
        y = np.array(self.data) # snapshot: the callback keeps appending while we draw
        if len(y):
            self.plt.setData(x=np.arange(len(y)) / FS, y=y)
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
rawPlot = QtPanningPlot(l, "Raw (fraction of VREF)", (0, 1))
filteredPlot = QtPanningPlot(l, f"Band-pass {LOW}-{HIGH} Hz", (-0.5, 0.5))
bandpass = IIRfilter(SOS) # our chain of 2nd order sections

# called for every new sample from the Arduino
def callBack(data):
    if data > 1 or round(data * 1023) == 512: # glitches (see record.py): drop the sample
        return
    rawPlot.addData(data)
    filteredPlot.addData(bandpass.dofilter(data))

board = Arduino(PORT)
board.samplingOn(1000 / samplingRate)
board.analog[0].register_callback(callBack)
board.analog[0].enable_reporting()
mw.show()
pg.exec()
board.exit() # closes the serial port
print("Finished")
