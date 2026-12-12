# Real-time typing speed monitor (ENG4053 DSP, Assignment 3)

A piezo disc on the keyboard picks up the click of every key. An Arduino Nano Every samples it at ~1004.5 Hz
(pyFirmata2 callbacks), our IIR filter chain band-passes it (100-395 Hz), the clicks are counted and an
IIR low-pass turns them into words per minute, shown as a level: slow, normal, fast or ultra.

## Files
- `iir_filter.py`: IIR filter class, a chain of 2nd order sections (Task 2)
- `test_iir.py`: unit tests, time and frequency domain; they run whenever the class is imported by the main program (Task 2)
- `benchmark.py`: speed of different coding approaches for the 2nd order section (Task 2)
- `filter_design.py`: recordings, their spectra and the band-pass design (SOS coefficients) (Task 1)
- `typing_speed.py`: click detector and typing speed; run it to replay the recordings through the real-time code (Task 4)
- `typing_monitor.py`: real-time demo: raw and filtered signal, typing speed, keystrokes detected / typed (type into its window), a green circle that flashes per detected keystroke, callback timing check; when the window closes it saves the run to `data/monitor/monitorN.tsv` and plots it (Tasks 3, 4)
- `record.py`: records the piezo signal and the key presses to `data/recordings/`
- `saveSVGPDF.py`: helper that saves matplotlib figures as PDF and SVG in `Report/figs/`
- `data/recordings/good_test_<speed>.tsv`: reference recordings with their key log (slow, medium, fast, ultra)
- `data/monitor/monitorN.tsv`: live runs saved by `typing_monitor.py`, one row per sample: raw, band-pass, click, WPM
- `cpp/StandardFirmata/`: Arduino firmware: StandardFirmata with one added line, `analogReference(INTERNAL1V5)`

## Running
Python 3 with numpy, scipy, matplotlib, pyfirmata2, pyqtgraph and PyQt6:

    pip install numpy scipy matplotlib pyfirmata2 pyqtgraph PyQt6

Every script runs without the Arduino except `typing_monitor.py` and `record.py`, which need the
board with the firmware above, piezo on A0. On Ubuntu the serial port needs the `dialout` group:
`sudo usermod -aG dialout $USER`, then log out and back in.
