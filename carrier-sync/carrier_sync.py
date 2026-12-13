"""Compare feedforward squaring and a feedback Costas loop on one BPSK burst."""

import argparse
import json
from dataclasses import asdict, dataclass
from pathlib import Path

import numpy as np


@dataclass(frozen=True)
class Config:
    bits: int = 4096
    preamble: int = 512
    rate: float = 1000.0
    sps: int = 4
    offset_hz: float = 8.0
    step_hz: float = 0.0
    phase_deg: float = 55.0
    ebn0_db: float = 8.0
    bandwidth: float = 0.025
    seed: int = 42

    def __post_init__(self):
        if self.bits < 1 or self.preamble < 1 or self.sps < 1 or self.seed < 0:
            raise ValueError("bits, preamble and sps must be positive; seed must be nonnegative")
        if not np.isfinite(
            [self.rate, self.offset_hz, self.step_hz, self.phase_deg, self.ebn0_db, self.bandwidth]
        ).all():
            raise ValueError("all simulation parameters must be finite")
        if (
            self.rate <= 0
            or max(abs(self.offset_hz), abs(self.offset_hz + self.step_hz)) >= self.rate / 4
        ):
            raise ValueError("both carrier offsets must be strictly inside ±symbol rate / 4")
        if not 0 < self.bandwidth <= 0.2:
            raise ValueError("normalized loop bandwidth must be in (0, 0.2]")
        if not -100 <= self.ebn0_db <= 300:
            raise ValueError("Eb/N0 must be between -100 and 300 dB")


@dataclass
class Burst:
    samples: np.ndarray  # rows are symbols, columns are complex I/Q samples
    data: np.ndarray  # transmitted BPSK signs
    time: np.ndarray  # symbol centers in seconds
    phase: np.ndarray  # true carrier phase at symbol centers, radians
    hz: np.ndarray


@dataclass
class Recovery:
    symbols: np.ndarray
    phase: np.ndarray
    hz: np.ndarray

    def phase_error_deg(self, burst: Burst) -> np.ndarray:
        """Signed carrier error modulo 180°, independent of BPSK polarity."""
        return (np.rad2deg(burst.phase - self.phase) + 90) % 180 - 90


def generate(cfg: Config, carrier_hz: float = 0.0) -> Burst:
    """Generate complex samples; phase and hz describe the residual after mixing."""
    rng = np.random.default_rng(cfg.seed)
    count = cfg.preamble + cfg.bits
    data = 2 * rng.integers(0, 2, count) - 1
    fs = cfg.rate * cfg.sps
    t = np.arange(count * cfg.sps).reshape(count, cfg.sps) / fs
    step_time = (cfg.preamble + cfg.bits // 2) / cfg.rate
    # Integrate the frequency step so there is no phase discontinuity.
    cycles = cfg.offset_hz * t + cfg.step_hz * np.maximum(t - step_time, 0)
    phase = np.deg2rad(cfg.phase_deg) + 2 * np.pi * cycles
    # After averaging one symbol, each noise component has variance N0/2 for Eb=1.
    sigma = np.sqrt(cfg.sps / (2 * 10 ** (cfg.ebn0_db / 10)))
    noise = sigma * (rng.normal(size=t.shape) + 1j * rng.normal(size=t.shape))
    samples = data[:, None] * np.exp(1j * (phase + 2 * np.pi * carrier_hz * t)) + noise
    hz = cfg.offset_hz + cfg.step_hz * (t[:, 0] >= step_time)
    return Burst(samples, data, t.mean(axis=1), phase.mean(axis=1), hz)


def square_law(samples: np.ndarray, rate: float) -> Recovery:
    """Estimate one carrier for the entire burst, without any known symbols."""
    count, sps = samples.shape
    fs = rate * sps
    squared = samples.ravel() ** 2  # (+1)^2 = (-1)^2 = 1
    nfft = 1 << (8 * squared.size - 1).bit_length()
    window = np.hanning(squared.size) if squared.size >= 4 else np.ones(squared.size)
    spectrum = np.abs(np.fft.fft(squared * window, nfft))
    peak = int(spectrum.argmax())
    # Interpolate the log magnitude around the peak, including across FFT bin 0.
    bins = np.array([peak - 1, peak, peak + 1]) % nfft
    left, mid, right = np.log(np.maximum(spectrum[bins], 1e-30))
    curvature = left - 2 * mid + right
    delta = 0.5 * (left - right) / curvature if curvature < 0 else 0.0
    signed_bin = (peak + delta + nfft / 2) % nfft - nfft / 2
    hz = signed_bin * fs / (2 * nfft)
    ramp = 2 * np.pi * hz * np.arange(squared.size) / fs
    initial = np.angle(np.sum(squared * np.exp(-2j * ramp))) / 2
    phase = (ramp + initial).reshape(samples.shape)
    symbols = (samples * np.exp(-1j * phase)).mean(axis=1)
    return Recovery(symbols, phase.mean(axis=1), np.full(count, hz))


def costas_loop(samples: np.ndarray, rate: float, bandwidth: float) -> Recovery:
    """Second-order decision-directed BPSK loop, starting at zero phase and offset."""
    count, sps = samples.shape
    damping = 1 / np.sqrt(2)
    theta = bandwidth / (damping + 1 / (4 * damping))
    denominator = 1 + 2 * damping * theta + theta**2
    alpha = 4 * damping * theta / denominator
    beta = 4 * theta**2 / denominator

    symbols = np.empty(count, complex)
    phase = np.empty(count)
    hz = np.empty(count)
    within_symbol = (np.arange(sps) - (sps - 1) / 2) / sps
    angle = omega = 0.0  # center phase and radians per symbol
    for k, row in enumerate(samples):
        phase[k] = angle
        hz[k] = omega * rate / (2 * np.pi)
        # Mix with the NCO and integrate the rectangular pulse before detection.
        z = np.mean(row * np.exp(-1j * (angle + omega * within_symbol)))
        symbols[k] = z
        error = z.imag if z.real >= 0 else -z.imag
        omega += beta * error
        angle = (angle + omega + alpha * error + np.pi) % (2 * np.pi) - np.pi
    return Recovery(symbols, phase, hz)


def resolve_polarity(result: Recovery, preamble: np.ndarray) -> Recovery:
    """Fix the BPSK half-turn ambiguity once, using only the end of training."""
    start = max(0, len(preamble) - 64)
    correlation = np.dot(preamble[start:], result.symbols.real[start : len(preamble)])
    if correlation < 0:
        return Recovery(-result.symbols, result.phase + np.pi, result.hz)
    return result


def measure(burst: Burst, result: Recovery, preamble: int) -> dict:
    payload = slice(preamble, None)
    decisions = result.symbols.real[payload] >= 0
    errors = int(np.count_nonzero(decisions != (burst.data[payload] > 0)))
    return {
        "mean_offset_hz": float(result.hz[payload].mean()),
        "frequency_rmse_hz": float(np.sqrt(np.mean((result.hz[payload] - burst.hz[payload]) ** 2))),
        "phase_rmse_deg": float(np.sqrt(np.mean(result.phase_error_deg(burst)[payload] ** 2))),
        "bit_errors": errors,
        "ber": errors / decisions.size,
    }


def recover(cfg: Config, burst: Burst):
    estimates = {
        "Square-law": square_law(burst.samples, cfg.rate),
        "Costas loop": costas_loop(burst.samples, cfg.rate, cfg.bandwidth),
    }
    results = {
        name: resolve_polarity(r, burst.data[: cfg.preamble]) for name, r in estimates.items()
    }
    metrics = {name: measure(burst, r, cfg.preamble) for name, r in results.items()}
    return burst, results, metrics


def simulate(cfg: Config):
    return recover(cfg, generate(cfg))


def main():
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.ArgumentDefaultsHelpFormatter
    )
    parser.add_argument("--bits", type=int, default=Config.bits, help="payload bits")
    parser.add_argument("--preamble", type=int, default=Config.preamble, help="training symbols")
    parser.add_argument("--rate", type=float, default=Config.rate, help="symbol rate in baud")
    parser.add_argument("--sps", type=int, default=Config.sps, help="samples per symbol")
    parser.add_argument(
        "--offset-hz", type=float, default=Config.offset_hz, help="initial frequency offset in Hz"
    )
    parser.add_argument(
        "--step-hz",
        type=float,
        default=Config.step_hz,
        help="frequency change halfway through payload",
    )
    parser.add_argument(
        "--phase-deg", type=float, default=Config.phase_deg, help="initial carrier phase in degrees"
    )
    parser.add_argument(
        "--ebn0-db", type=float, default=Config.ebn0_db, help="energy per bit / noise density in dB"
    )
    parser.add_argument(
        "--bandwidth",
        type=float,
        default=Config.bandwidth,
        help="Costas noise bandwidth / symbol rate",
    )
    parser.add_argument("--seed", type=int, default=Config.seed, help="random seed")
    parser.add_argument("--output", type=Path, default=Path("results"), help="output directory")
    parser.add_argument("--no-plot", action="store_true", help="skip PNG generation")
    args = vars(parser.parse_args())
    output = args.pop("output")
    no_plot = args.pop("no_plot")
    try:
        cfg = Config(**args)
    except ValueError as exc:
        parser.error(str(exc))
    burst, results, metrics = simulate(cfg)
    output.mkdir(parents=True, exist_ok=True)
    report = {"config": asdict(cfg), "payload_metrics": metrics}
    (output / "metrics.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(
        f"Payload: {cfg.bits} bits | Eb/N0: {cfg.ebn0_db:g} dB | initial offset: {cfg.offset_hz:g} Hz | step: {cfg.step_hz:g} Hz"
    )
    print("Method        Mean (Hz)  Freq RMSE (Hz)  Phase RMSE (deg)  Errors       BER")
    for name, m in metrics.items():
        print(
            f"{name:12} {m['mean_offset_hz']:10.4f} {m['frequency_rmse_hz']:15.4f}"
            f" {m['phase_rmse_deg']:17.3f} {m['bit_errors']:7} {m['ber']:9.3g}"
        )
    if not no_plot:
        from plot_sync import plot

        plot(cfg, burst, results, metrics, output / "comparison.png")
    print(f"Results: {output.resolve()}")


if __name__ == "__main__":
    main()
