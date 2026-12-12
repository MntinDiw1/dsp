# Envelope (leaky integrator) detector: tried, not used

Experiment from leakyTEST.py: band-pass -> |.| -> 1st order IIR low-pass (envelope) -> trigger with hysteresis
-> rate low-pass, all through our IIR class. It replaced the 40 ms hold-off for testing on 12 Dec. It is not in the
final pipeline: on our four recordings it gives no measurable improvement in detection or false clicks, and it
costs more (see leaky_cost.py).

- typing_speed.py: detector and replay of the recordings (process() returns band-pass, envelope, click)
- typing_monitor.py: live version (saves 5 columns: raw, band-pass, envelope, click, WPM)
- optimise.py: random search of ENV_FC, TRIGGER and REARM (band-pass fixed at 102-393 Hz)
- leaky_cost.py: cost against the hold-off detector (arithmetic, delay, run time, keystrokes, false clicks)
- data/monitor/monitor1-3.tsv: live runs on the board, 12 Dec, band-pass 100-395 Hz,
  envelope cut-off 88.3, 40 and 15 Hz (read back from the saved envelope)

They use iir_filter.py and filter_design.py from ASS03, so run them from ASS03:

```
PYTHONPATH=. python leaky_detector/leaky_cost.py
```

(PowerShell: `$env:PYTHONPATH="."` first.) Figures are saved as Report/figs/leaky_*.
