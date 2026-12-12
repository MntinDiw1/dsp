# Dynamic-threshold leaky envelope detector

Causal, sample-by-sample click detector using our `IIRfilter` class and a peak-following dynamic threshold:

`band-pass (102-393 Hz) -> |.| -> 1st-order IIR leaky envelope (11.5 Hz) -> dynamic threshold -> rate low-pass (0.2 Hz)`

## How the dynamic threshold works
1. **Idle floor (`FLOOR = 3.72` ADC steps):** sits above the quiet envelope noise floor and light pre-typing hand contact, giving zero quiet false clicks and `+0.0 ms` median detection delay vs hold-off.
2. **Peak tracking (`DROP = 0.55`):** when the envelope rises above the threshold, a click (`0.5` keystrokes, key-down + key-up) is registered and the threshold rides up to the detected peak. Peak tracking ends once the envelope falls below `55%` of that peak.
3. **Exponential drop (`DECAY_TAU = 9.9 ms`):** after the peak, the threshold decays exponentially toward the baseline (`thr = base + (thr - base) * decay`), gliding over secondary ringing bumps while dropping low enough in time for rapid touch-typing.
4. **Gentle adaptive baseline (`BASE_SCALE = 0.04`, `BASE_TAU = 0.6 s`):** tracks slow typing activity so the baseline rests at `3.72` ADC steps when idle and adapts gently during typing.

## Results
- **Live key-logged run (`monitor1.tsv`, 445 keys):** `445.5 / 445` (`100%`), `55.7` WPM (key log `55.6` WPM), `0` quiet false clicks (`loss = 0.0033`).
- **Reference `good_test_*` recordings (32 logged keys each):** `32.0 / 35.0 / 35.0 / 30.5` detected keystrokes, `0` quiet false clicks, `0.4x-0.8x` soft-typing loss `1.8x-2.6x` lower than fixed hold-off.
- **Runtime:** `~2.2 us/sample` (`0.22%` of the `996 us` sampling interval), `+0.6 us` over hold-off (`1.7 us/sample`).

## Files
- `typing_speed.py`: `TypingSpeed` detector (`process()` returns band-pass, envelope, dynamic threshold, click), `plot_run()`, and replay of the four reference recordings (`leaky_detection`, `leaky_zoom`, `leaky_wpm`).
- `typing_monitor.py`: live `pyqtgraph` monitor running both the dynamic-threshold leaky detector and the fixed band-pass hold-off detector (`ASS03/typing_speed.py`) in parallel, with a live `detected/typed` score readout and reset button; saves 6-column runs (`raw, band-pass, envelope, threshold, click, WPM`) plus a `# keys:` log header to `data/monitor/monitorN.tsv`.
- `optimise.py`: two-stage offline search for `ENV_FC`, `FLOOR` (`2-3` ADC steps), `DECAY_TAU`, `DROP`, and `BASE_SCALE`; automatically loads any key-logged `monitor*.tsv` runs in `data/monitor/` (or falls back to the 4 reference recordings) (`leaky_opt_sensitivity`, `leaky_opt_comparison`).
- `leaky_cost.py`: arithmetic, delay, nominal accuracy, amplitude-scaling robustness (`0.4x-2.0x`), and runtime comparison against the hold-off detector (`leaky_robustness`).
- `data/monitor/monitor1-3.tsv`: earlier 5-column live runs from 12 Dec (still readable by `plot_run()`).

## Running
Each script adds the parent `ASS03/` folder to `sys.path` automatically, so they run directly from any directory:

```
python ASS03/leaky_detector/typing_speed.py
python ASS03/leaky_detector/leaky_cost.py
python ASS03/leaky_detector/optimise.py
python ASS03/leaky_detector/typing_monitor.py
```

Figures are saved to `ASS03/Report/figs/leaky_*.{pdf,svg}`.
