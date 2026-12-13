import json
import math
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np

from carrier_sync import Config, Recovery, generate, measure, resolve_polarity, simulate


class CarrierTests(unittest.TestCase):
    def test_high_snr_signed_offsets_and_half_turn(self):
        for offset, phase, sps in [(-9.37, 145, 1), (0, 180, 2), (8.23, -75, 5)]:
            with self.subTest(offset=offset):
                cfg = Config(bits=1024, offset_hz=offset, phase_deg=phase, sps=sps, ebn0_db=80)
                _, _, metrics = simulate(cfg)
                for m in metrics.values():
                    self.assertLess(m["frequency_rmse_hz"], 0.001)
                    self.assertLess(m["phase_rmse_deg"], 0.01)
                    self.assertEqual(m["bit_errors"], 0)

    def test_default_noisy_burst(self):
        cfg = Config()
        burst, results, metrics = simulate(cfg)
        np.testing.assert_array_equal(generate(cfg).samples, burst.samples)
        self.assertEqual(results["Costas loop"].hz[0], 0)
        for m in metrics.values():
            self.assertLess(abs(m["mean_offset_hz"] - cfg.offset_hz), 0.02)
            self.assertLess(m["phase_rmse_deg"], 5)
            self.assertLess(m["ber"], 0.002)

    def test_frequency_step(self):
        cfg = Config(step_hz=5)
        burst, results, metrics = simulate(cfg)
        split = cfg.preamble + cfg.bits // 2
        self.assertEqual(burst.hz[split - 1], 8)
        self.assertEqual(burst.hz[split], 13)
        self.assertEqual(np.ptp(results["Square-law"].hz), 0)
        self.assertAlmostEqual(results["Costas loop"].hz[-512:].mean(), 13, delta=0.1)
        self.assertLess(metrics["Costas loop"]["ber"], 0.002)
        self.assertGreater(metrics["Square-law"]["ber"], 0.15)

    def test_noise_scaling_against_coherent_bpsk(self):
        # With perfect carrier knowledge, the BER is Q(sqrt(2 Eb/N0)).
        for sps in (1, 4):
            cfg = Config(bits=40000, sps=sps, ebn0_db=2, phase_deg=0, offset_hz=0)
            burst = generate(cfg)
            symbols = burst.samples[cfg.preamble :].mean(axis=1)
            ber = np.mean(np.sign(symbols.real) != burst.data[cfg.preamble :])
            theory = math.erfc(math.sqrt(10 ** (cfg.ebn0_db / 10))) / 2
            self.assertAlmostEqual(ber, theory, delta=0.004)

    def test_polarity_is_not_refitted_to_payload(self):
        cfg = Config(bits=100, preamble=10)
        burst = generate(cfg)
        symbols = burst.data.copy()
        symbols[: cfg.preamble] *= -1
        result = Recovery(symbols, burst.phase, burst.hz)
        corrected = resolve_polarity(result, burst.data[: cfg.preamble])
        metrics = measure(burst, corrected, cfg.preamble)
        self.assertEqual(metrics["ber"], 1)
        self.assertAlmostEqual(metrics["phase_rmse_deg"], 0)

    def test_invalid_parameters(self):
        for kwargs in (
            {"bits": 0},
            {"sps": 0},
            {"preamble": 0},
            {"offset_hz": -250},
            {"step_hz": 245},
            {"bandwidth": 0},
            {"phase_deg": np.nan},
        ):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                Config(**kwargs)

    def test_cli_produces_metrics_and_plot(self):
        with tempfile.TemporaryDirectory() as tmp:
            script = Path(__file__).with_name("carrier_sync.py")
            subprocess.run(
                [sys.executable, str(script), "--bits", "256", "--output", tmp],
                check=True,
                capture_output=True,
            )
            report = json.loads((Path(tmp) / "metrics.json").read_text(encoding="utf-8"))
            self.assertEqual(report["config"]["bits"], 256)
            self.assertEqual(set(report["payload_metrics"]), {"Square-law", "Costas loop"})
            self.assertTrue((Path(tmp) / "comparison.png").read_bytes().startswith(b"\x89PNG"))


if __name__ == "__main__":
    unittest.main()
