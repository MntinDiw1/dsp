# records the piezo signal on A0 (glitch samples held) and the key presses to data/recordings/good_testN.tsv
# click on the window, type, then close the window to save

from pathlib import Path
import time
import numpy as np
import matplotlib.pyplot as plt
import matplotlib.animation as animation
from pyfirmata2 import Arduino


DATA_DIR = Path(__file__).resolve().parent / "data" / "recordings" # recordings with their key log
SAMPLE_RATE = 1000 # requested sampling rate (Hz), the StandardFirmata maximum
VREF = 1.5 # ADC reference (V): analogReference(INTERNAL1V5) in cpp/StandardFirmata
PLOT_N = 2 * SAMPLE_RATE # 2 s on screen

# name the recording good_test1, good_test2, ...
n = 1
while (DATA_DIR / f"good_test{n}.tsv").exists():
    n += 1
name = f"good_test{n}"


# --- KEY LOGGER ---
samples = [] # A0 as a fraction of VREF
keys = [] # [sample index, key] per key press
first_t = last_t = None # times of the first and last sample, for the measured fs

def on_sample(value):
    global first_t, last_t
    if value > 1.0 or (round(value * 1023) == 512 and samples and abs(value - samples[-1]) * 1023 > 20):
        if not samples:
            return
        value = samples[-1] # causal sample-and-hold keeps uniform sample timing
    last_t = time.perf_counter()
    if first_t is None:
        first_t = last_t
    samples.append(value)

def key_press(press):
    key = "space" if press.key == " " else press.key # a space would be invisible in the key log
    keys.append([len(samples), key]) # sample index when matplotlib reports the key: it lags the piezo (see filter_design.py)

# disable matplotlib keyboard shortcuts (q would close the window)
for k in plt.rcParams:
    if k.startswith("keymap."):
        plt.rcParams[k] = []


# --- RECORDING ---
PORT = Arduino.AUTODETECT
board = Arduino(PORT) # default baud rate (57600), as in StandardFirmata
board.analog[0].register_callback(on_sample)
board.samplingOn(1000 // SAMPLE_RATE) # sampling interval in ms
board.analog[0].enable_reporting()

plt.figure()
plt.title("Type here, close the window to stop")
plt.gcf().canvas.mpl_connect("key_press_event", key_press)
line, = plt.plot(np.zeros(PLOT_N))
plt.ylim(0, VREF) # full ADC range, so clipping is visible
plt.ylabel("Voltage (V)")

def update(frame):
    if len(samples) >= PLOT_N:
        line.set_ydata(np.array(samples[-PLOT_N:]) * VREF)

ani = animation.FuncAnimation(plt.gcf(), update, interval=50, cache_frame_data=False) # redraw every 50 ms, outside the callback
plt.show() # blocks until the window is closed
board.exit() # also stops sampling and closes the serial port


# --- SAVE ---
if len(samples) >= 2 and last_t > first_t:
    fs = (len(samples) - 1) / (last_t - first_t) # measured sampling rate
    # header: key list at the top of the file (np.loadtxt skips these # lines), samples below
    key_list = "\n".join(f"{i}\t{i / fs:.3f}\t{key}" for i, key in keys)
    header = f"fs = {fs:.2f} Hz, VREF = {VREF} V, samples: A0 as fraction of AREF\nkeys: sample index, time (s), key\n{key_list}"
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    np.savetxt(DATA_DIR / f"{name}.tsv", samples, fmt="%.4f", header=header)
    print(f"Saved {name}: {len(samples)} samples, {len(keys)} key presses, fs {fs:.2f} Hz, DC bias {np.mean(samples) * VREF:.3f} V")
