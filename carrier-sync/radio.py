"""Sampled complex RF front end and plot data for the interactive simulator."""

from dataclasses import dataclass, replace
from functools import lru_cache
from math import ceil, isfinite

import numpy as np

from carrier_sync import Burst, Config, Recovery, generate, recover

# name: label, unit, minimum, maximum, slider step, initial value
CONTROLS = {
    "carrier": ("Carrier frequency", "MHz", 1, 50, 0.1, 20),
    "rate": ("Symbol rate", "MBd", 1, 5, 0.1, 4),
    "offset": ("Frequency offset", "kHz", -200, 200, 1, 32),
    "step": ("Midpoint step", "kHz", -200, 200, 1, 0),
    "phase": ("Initial phase", "°", -180, 180, 1, 55),
    "snr": ("Eb/N₀", "dB", -5, 60, 1, 30),
    "bandwidth": ("Loop bandwidth", "% rate", 0.1, 15, 0.1, 2.5),
    "bits": ("Payload bits", "", 128, 2048, 1, 1024),
    "preamble": ("Preamble symbols", "", 64, 512, 1, 256),
    "seed": ("Random seed", "", 0, 999999, 1, 42),
}


def parameters(values):
    options = {}
    for key, (label, unit, lo, hi, _, default) in CONTROLS.items():
        value = values.get(key, default)
        if type(value) not in (int, float) or not lo <= value <= hi:
            raise ValueError(f"{label} must be between {lo} and {hi} {unit}.")
        if key in ("bits", "preamble", "seed") and type(value) is not int:
            raise ValueError(f"{label} must be an integer.")
        options[key] = value
    cfg = Config(
        rate=options["rate"] * 1e6,
        offset_hz=options["offset"] * 1e3,
        step_hz=options["step"] * 1e3,
        phase_deg=options["phase"],
        ebn0_db=options["snr"],
        bandwidth=options["bandwidth"] / 100,
        bits=options["bits"],
        preamble=options["preamble"],
        seed=options["seed"],
    )
    return cfg, options["carrier"] * 1e6


@dataclass
class Capture:
    cfg: Config
    carrier: float
    rf: np.ndarray
    burst: Burst
    results: dict[str, Recovery]
    metrics: dict

    @property
    def fs(self):
        return self.cfg.rate * self.rf.shape[1]

    def waveform(self, start, cycles):
        """Reconstruct both oscillators around their symbol-center phase estimates."""
        if not isfinite(start) or not 1 <= cycles <= 64:
            raise ValueError("Invalid time window.")
        size = min(self.rf.size, round(cycles * self.fs / self.carrier) + 1)
        sps = self.rf.shape[1]
        first = max(0, min(round(start * sps), self.rf.size - size))
        indices = np.arange(first, first + size)
        k = indices // sps
        time = indices / self.fs
        local_time = time - self.burst.time[k]

        def oscillator(phase, hz):
            angle = phase[k] + 2 * np.pi * (self.carrier * time + hz[k] * local_time)
            return np.cos(angle)

        reference = oscillator(self.burst.phase, self.burst.hz)
        return {
            "start": first / sps,
            "end": (first + size - 1) / sps,
            "reference": reference.tolist(),
            "tx": (self.burst.data[k] * reference).tolist(),
            "rx": self.rf.ravel()[indices].tolist(),
            "recovered": [oscillator(r.phase, r.hz).tolist() for r in self.results.values()],
        }

    def spectrum(self):
        # Keep the largest bin in each display bucket so narrow peaks survive reduction.
        x = self.rf.ravel()
        nfft = 1 << (x.size - 1).bit_length()
        stop = min(self.fs / 2, max(12e6, 2.5 * self.carrier + 2 * self.cfg.rate))
        count = int(stop * nfft / self.fs)
        stride = max(1, ceil(count / 1800))
        bins = np.arange(0, count, stride)
        window = np.hanning(x.size)

        def trace(signal):
            magnitude = np.abs(np.fft.rfft((signal - signal.mean()) * window, nfft))[:count]
            peaks = np.maximum.reduceat(magnitude, bins)
            return (20 * np.log10(np.maximum(peaks / max(peaks.max(), 1e-15), 1e-5))).tolist()

        return {"mhz": (bins * self.fs / nfft / 1e6).tolist(), "traces": [trace(x), trace(x**2)]}

    def tracking(self):
        methods = self.results.values()
        return {
            "time": (self.burst.time * 1e6).tolist(),
            "offset": [(f / 1e3).tolist() for f in [self.burst.hz, *(r.hz for r in methods)]],
            "phase": [r.phase_error_deg(self.burst).tolist() for r in methods],
        }


@lru_cache(maxsize=1)
def capture(cfg: Config, carrier: float) -> Capture:
    # Integer decimation keeps symbol boundaries exact. Sample both sides of
    # the frequency step at >=16 points per cycle, including at 50 MHz.
    highest = carrier + cfg.offset_hz + max(0, cfg.step_hz)
    ratio = max(8, ceil(16 * highest / (cfg.rate * cfg.sps)))
    radio_cfg = replace(cfg, sps=ratio * cfg.sps)
    radio = generate(radio_cfg, carrier)
    rf = radio.samples.real.copy()
    t = np.arange(radio.samples.size) / (cfg.rate * radio_cfg.sps)
    # Ideal quadrature mixer followed by a boxcar decimator. Averaging reduces
    # each noise component's variance by ratio, preserving the requested Eb/N0.
    mixed = radio.samples.ravel() * np.exp(-2j * np.pi * carrier * t)
    iq = mixed.reshape(len(radio.data), cfg.sps, ratio).mean(axis=2)
    burst, results, metrics = recover(cfg, replace(radio, samples=iq))
    return Capture(cfg, carrier, rf, burst, results, metrics)


def simulate_view(request):
    cfg, carrier = parameters(request["settings"])
    run = capture(cfg, carrier)
    view = request["view"]
    if view == "waveform":
        data = run.waveform(request["start"], request["cycles"])
    elif view == "spectrum":
        data = run.spectrum()
    elif view == "tracking":
        data = run.tracking()
    else:
        raise ValueError("Unknown view.")
    return {"data": data, "fs": run.fs, "metrics": run.metrics}
