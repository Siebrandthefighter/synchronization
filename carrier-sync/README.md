# BPSK carrier synchronization in Python 3.13

Compare two independent receivers on the **same complex I/Q samples**: a
square-law FFT estimator and a second-order Costas loop. The first looks at
the entire burst, while the second updates its oscillator once per symbol.
Neither receiver gets the true carrier frequency, phase or payload bits.

## Run

From the directory containing `carrier_sync.py` (Python 3.13 with `venv`):

```sh
python3.13 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python carrier_sync.py
python carrier_sync.py --step-hz 5 --output results/step
python -m unittest -v
```

On Windows, use `py -3.13 -m venv .venv` and `.venv\Scripts\Activate.ps1`
in PowerShell. No graphical desktop or radio hardware is required.

The default run prints a comparison and writes `results/metrics.json` (settings
and payload metrics) and `results/comparison.png` (constellations, carrier
offset and phase error). Use `--output` to keep runs separate, `--no-plot`
to skip rendering, and `--help` for all parameters and defaults.

```sh
# Noisier burst, negative offset and a phase beyond 90 degrees
python carrier_sync.py --offset-hz -6 --phase-deg 140 --ebn0-db 4 --seed 7 --output results/noisy
# Explore the loop bandwidth / tracking tradeoff
python carrier_sync.py --step-hz 5 --bandwidth 0.015 --output results/narrow
```

## Signal model

This is a simulation **after nominal carrier downconversion**, with ideal
symbol timing, unit amplitude, rectangular BPSK pulses and additive white
Gaussian noise. Thus 8 Hz means an 8 Hz residual offset, not the RF carrier.
For symbol `a[k]` in {-1, +1} and sample time `t = n / (rate * sps)`:

```text
r[n] = a[k] exp(j φ(t)) + w[n]
φ(t) = φ₀ + 2π (offset_hz t + step_hz max(0, t - t_step))
```

The optional step starts after `floor(bits / 2)` payload symbols and preserves
phase continuity. At `Eb = 1`, each real and imaginary noise component has
variance `sps / (2 * 10^(ebn0_db / 10))`. Averaging a symbol after ideal
derotation therefore gives noise variance `N0/2` per component regardless
of oversampling. The seed controls data and noise.

## Recovery and scoring

1. **Square-law transformation.** Complex squaring (not magnitude squaring)
   removes the BPSK signs because `a[k]² = 1`, leaving a tone at twice the
   carrier offset. A Hann-windowed, zero-padded FFT and three-bin log-peak
   interpolation estimate its signed frequency. Divide by two, remove the
   doubled phase ramp and halve the angle of the coherent sum. Derotate the
   original samples before averaging. The result is a single constant
   frequency estimate, even when the signal changes.
2. **Costas loop.** Start at zero phase and frequency. Mix with the local
   oscillator, average each symbol to obtain `I + jQ`, and use `sign(I) Q`
   as the phase detector. A proportional-integral loop updates angular
   frequency `ω ← ω + β e` and phase `θ ← θ + ω + α e`. The damping factor
   is `1/√2`; `--bandwidth` is the normalized loop noise bandwidth in units
   of symbol rate. A wider loop can acquire and track faster but admits more
   noise. The loop does not use the FFT estimate.

Both methods recover carrier phase only modulo 180°. Correlation with the
last 64 known preamble symbols (or all if shorter) selects the polarity
**once**. A later polarity slip is not silently corrected. Metrics exclude
the preamble: mean estimated offset, frequency RMSE, phase RMSE wrapped to
[-90°, 90°), bit errors and bit error rate (errors / payload bits).
Phase RMSE alone cannot reveal a 180° inversion, so check BER as well.

Both offsets must be strictly within ±¼ of the symbol rate to avoid ambiguity
at the symbol-rate detector. This is **not** a guarantee of lock. Large
offsets, short preambles, narrow bandwidth or low Eb/N0 can prevent acquisition.

## Reference experiment

At 1,000 baud, four samples per symbol, 512 training symbols, 4,096 payload
bits, 55° initial phase, 8 dB Eb/N0 and seed 42:

| Offset | Receiver | Frequency RMSE (Hz) | Phase RMSE | Bit errors |
|---|---|---:|---:|---:|
| 8 Hz | Square-law | 0.0007 | 0.28° | 0 |
| 8 Hz | Costas loop | 0.2811 | 3.69° | 0 |
| 8 → 13 Hz | Square-law | 3.5403 | 36.82° | 994 |
| 8 → 13 Hz | Costas loop | 0.4832 | 4.16° | 1 |

The batch estimate benefits from averaging a steady tone over the whole
record. The feedback loop follows the step at the cost of noise in its
instantaneous estimates. These are single seeded trials, not theoretical
BERs or universal performance bounds.

To inspect the time series from Python:

```python
from carrier_sync import Config, simulate

burst, recovered, metrics = simulate(Config(step_hz=5))
loop = recovered["Costas loop"]
print(burst.time[-5:], loop.hz[-5:], loop.phase_error_deg(burst)[-5:])
```
