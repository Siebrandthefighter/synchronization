import json
import threading
import unittest
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer

import numpy as np

from gui import Handler
from radio import capture, parameters, simulate_view


class RadioTests(unittest.TestCase):
    def test_high_frequency_carrier_is_sampled_and_recovered(self):
        for carrier in (1, 12.75, 50):
            with self.subTest(mhz=carrier):
                cfg, hz = parameters({"carrier": carrier, "snr": 60, "offset": -20})
                run = capture(cfg, hz)
                self.assertGreaterEqual(run.fs, 16 * (hz + cfg.offset_hz))
                wave = run.waveform(cfg.preamble, 12)
                t = cfg.preamble / cfg.rate + np.arange(len(wave["tx"])) / run.fs
                ideal = np.cos(2 * np.pi * (hz + cfg.offset_hz) * t + np.deg2rad(cfg.phase_deg))
                np.testing.assert_allclose(wave["reference"], ideal, atol=1e-8)
                np.testing.assert_allclose(wave["rx"], wave["tx"], atol=0.06)
                for recovered in wave["recovered"]:
                    np.testing.assert_allclose(recovered, ideal, atol=0.01)
                for metric in run.metrics.values():
                    self.assertEqual(metric["bit_errors"], 0)
                    self.assertLess(metric["phase_rmse_deg"], 0.1)

    def test_doubled_rf_tone(self):
        for mhz in (20, 50):
            cfg, carrier = parameters({"carrier": mhz})
            spectrum = capture(cfg, carrier).spectrum()
            peak = spectrum["mhz"][np.argmax(spectrum["traces"][1])]
            self.assertAlmostEqual(peak, 2 * (mhz + cfg.offset_hz / 1e6), delta=0.1)

    def test_step_and_waveform_boundaries(self):
        cfg, carrier = parameters({"step": 20, "bits": 513})
        run = capture(cfg, carrier)
        split = cfg.preamble + cfg.bits // 2
        truth, square, loop = run.tracking()["offset"]
        self.assertEqual(truth[split - 1 : split + 1], [32, 52])
        self.assertEqual(np.ptp(square), 0)
        self.assertAlmostEqual(np.mean(loop[-50:]), 52, delta=0.5)
        self.assertEqual(run.waveform(-5, 1)["start"], 0)
        end = run.waveform(1e6, 64)
        self.assertEqual(end["rx"][-1], run.rf[-1, -1])
        self.assertLess(end["end"], cfg.bits + cfg.preamble)

    def test_limits(self):
        for settings in (
            {"carrier": 51},
            {"seed": 0.1},
            {"bits": 1e8},
            {"snr": None},
            {"carrier": 0},
            {"rate": 1, "offset": 200, "step": 100},
        ):
            with self.subTest(settings=settings), self.assertRaises(ValueError):
                parameters(settings)
        for cycles in (0, 65):
            with self.assertRaises(ValueError):
                simulate_view({"settings": {}, "view": "waveform", "start": 0, "cycles": cycles})

    def test_local_gui(self):
        with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            self.addCleanup(thread.join)
            self.addCleanup(server.shutdown)
            conn = HTTPConnection(*server.server_address, timeout=10)
            self.addCleanup(conn.close)
            for path in ("/", "/style.css", "/app.js", "/scope.js", "/controls"):
                conn.request("GET", path)
                response = conn.getresponse()
                self.assertEqual(response.status, 200)
                self.assertTrue(response.read())
            for view in ("waveform", "tracking", "spectrum", "invalid"):
                args = {"settings": {"carrier": 50}, "view": view, "start": 0, "cycles": 12}
                conn.request(
                    "POST", "/simulate", json.dumps(args), {"Content-Type": "application/json"}
                )
                response = conn.getresponse()
                data = json.loads(response.read())
                if view == "invalid":
                    self.assertEqual(response.status, 400)
                else:
                    self.assertEqual(response.status, 200)
                    self.assertGreater(data["fs"], 800e6)
                    self.assertEqual(data["metrics"]["Costas loop"]["bit_errors"], 0)
