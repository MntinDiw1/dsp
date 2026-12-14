# Real-time typing speed monitor (ENG4053 DSP, Assignment 3)

A piezo disc under the keyboard picks up the click of every key. An Arduino Nano Every samples it at ~1004.5 Hz
(pyFirmata2 callbacks) and every sample goes through our IIR filters, one sample in and one sample out:
a 150-400 Hz band-pass, a 12 Hz leaky integrator on |band-pass| (the envelope), a threshold that turns each rising
edge of the envelope into a click, and a 0.15 Hz rate low-pass that turns the clicks into words per minute
(5 keystrokes per word), shown as a level: slow, normal, fast or ultra.

## Running
Python 3 with numpy, scipy, matplotlib, pyfirmata2, pyqtgraph and PyQt6:

    pip install numpy scipy matplotlib pyfirmata2 pyqtgraph PyQt6
    python main.py          # unit tests, filters, replay of the speed-ramp recording (no Arduino needed)
    python main.py -scope   # the same, then the real-time monitor

`main.py` runs the unit tests, prints the filter coefficients, replays the speed-ramp recording through the
real-time code and plots it. With `-scope`, closing the plot starts the real-time monitor, which needs the Arduino
with the firmware below and the piezo on A0; without the board it stops there with a message.
Every script also runs on its own (`python <file>`); `typing_monitor.py`, `record.py` and `glitch_test.py` with a
label need the board. On Ubuntu the serial port needs the `dialout` group: `sudo usermod -aG dialout $USER`,
then log out and back in.

## Files
- `main.py`: the main program: unit tests, filters, replay and plot of the speed-ramp recording (raw, band-pass,
  envelope with the detected clicks, detected vs typed speed), then the real-time monitor with `-scope`
- `iir_filter.py`: our IIR filter (Task 2): `IIR2filter` is one 2nd order section (direct form II), `IIRfilter` a chain
  of them, one row `[b0, b1, b2, a0, a1, a2]` per section, as `scipy.signal.butter(..., output="sos")` gives them
- `test_iir.py`: unit tests of the IIR classes in the time and frequency domain (Task 2). They run when the file is
  imported, so before every program; run it directly to plot the impulse, magnitude and phase responses
- `benchmark.py`: time per sample of six coding approaches for the 2nd order section: direct form I and II, floats,
  numpy scalars, indexed arrays, fixed point integers (Task 2)
- `filter_design.py`: the three filter designs (band-pass, leaky integrator, rate low-pass) and the recording loader
  (Task 1). Run it to plot the reference recordings and their spectra (keystrokes vs quiet) with the band-pass
  response, and to print the mean click peak that sets the threshold
- `typing_speed.py`: `TypingSpeed`, the per-sample detector and typing speed used live (Task 4). Run it to replay the
  four reference recordings through the same code: detected vs logged keys and the typing speed
- `typing_monitor.py`: the real-time monitor (Tasks 3, 4): raw, band-pass and envelope scopes, the speed level,
  keystrokes detected vs typed (type into its window), a green circle and the board LED (pin 13) per detected
  keystroke, and the timing check: warnings for callbacks slower than the sampling interval, a sampling rate more
  than 5% off, and samples piling up in the serial buffer. When closed it saves the run to `data/monitor/` and plots it
- `record.py`: records the piezo signal and the key presses to `data/recordings/good_testN.tsv`
- `glitch_test.py`: ADC glitch test. `python glitch_test.py usb` (or `psu`) records 2 min of A0 with nobody typing;
  without a label it compares the saved runs in `data/glitch/`

## Data and firmware
- `data/recordings/good_test_<speed>.tsv`: reference recordings (slow, medium, fast, ultra) with their key log: the
  phrase "saad and will are electrowizards" on a Dell keyboard, after 5-10 s untouched
- `data/recordings/noisy_test_<speed>.tsv`: the same four speeds with the keyboard moved, music playing and sloppy typing
- `data/recordings/ramp_test.tsv`: typing speed gradually increasing, replayed by `main.py`
- `data/monitor/monitorN.tsv`: live runs saved by `typing_monitor.py`, one row per sample: raw, band-pass, envelope,
  click, WPM
- `data/glitch/*.tsv`: 2 min glitch test runs: USB, USB with a bulk capacitor on 5 V, external supply
- `cpp/StandardFirmata/`: Arduino firmware: StandardFirmata with one added line, `analogReference(INTERNAL1V5)`
  (1.5 V ADC reference, 1.47 mV per step)

Recordings store A0 as a fraction of the ADC reference, one sample per line, with the key log in the `#` header lines.
