#!/usr/bin/env python3
"""Regression checks for `selsyn comtrade` with binary COMTRADE .DAT files."""

import math
import os
import struct
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from tests.test_cli import run_cli  # noqa: E402
from tools.comtrade_viewer import ComtradeParser  # noqa: E402

NA, ND, N = 2, 3, 48


def build_records():
    recs = []
    for i in range(N):
        t = i / 3840.0
        va = int(round(1000 * math.sin(2 * math.pi * 60 * t)))
        ia = int(round(500 * math.cos(2 * math.pi * 60 * t)))
        dig = [(i // 8) % 2, (i // 16) % 2, 1 if i > 30 else 0]
        recs.append((i + 1, int(round(t * 1e6)), va, ia, dig))
    return recs


def write_cfg(path, fmt):
    lines = [
        "SELSYN_TEST,DEV1,1999", f"{NA + ND},{NA}A,{ND}D",
        "1,VA,A,,V,0.5,1.0,0.0,-32768,32767,1.0,1.0,S",
        "2,IA,A,,A,0.25,-2.0,0.0,-32768,32767,1.0,1.0,S",
        "1,TRIP,,,0", "2,PICKUP,,,0", "3,CB_OPEN,,,0",
        "60.0", "1", f"3840,{N}",
        "01/01/2026,00:00:00.000000", "01/01/2026,00:00:00.010000",
        fmt, "1.0",
    ]
    with open(path, "w") as f:
        f.write("\r\n".join(lines) + "\r\n")


def write_dat(path, fmt, recs):
    if fmt == "ASCII":
        with open(path, "w") as f:
            for s, t, va, ia, dig in recs:
                f.write(",".join(str(x) for x in [s, t, va, ia] + dig) + "\r\n")
        return
    code = {"BINARY": "hh", "BINARY32": "ii", "FLOAT32": "ff"}[fmt]
    with open(path, "wb") as f:
        for s, t, va, ia, dig in recs:
            word = sum((b & 1) << k for k, b in enumerate(dig))
            if fmt == "FLOAT32":
                va, ia = float(va), float(ia)
            f.write(struct.pack("<II" + code + "H", s, t, va, ia, word))


class TestComtradeBinary(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.recs = build_records()
        self.cfg = {}
        for fmt in ("ASCII", "BINARY", "BINARY32", "FLOAT32"):
            base = os.path.join(self.tmp.name, fmt.lower())
            write_cfg(base + ".cfg", fmt)
            write_dat(base + ".dat", fmt, self.recs)
            self.cfg[fmt] = base + ".cfg"

    def test_binary_formats_match_ascii(self):
        ref = ComtradeParser(self.cfg["ASCII"])
        self.assertEqual(len(ref.time_stamps_us), N)
        for fmt in ("BINARY", "BINARY32", "FLOAT32"):
            with self.subTest(fmt=fmt):
                p = ComtradeParser(self.cfg[fmt])
                self.assertEqual(p.time_stamps_us, ref.time_stamps_us)
                self.assertEqual(p.analog_data, ref.analog_data)
                self.assertEqual(p.digital_data, ref.digital_data)

    def test_cli_plots_binary_record(self):
        res = run_cli("comtrade", self.cfg["BINARY"], "--height", "6")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn(f"{N} samples", res.stdout)
        self.assertNotIn("No data recorded", res.stdout)

    def test_cli_reports_truncated_binary_record(self):
        dat = os.path.splitext(self.cfg["BINARY"])[0] + ".dat"
        with open(dat, "r+b") as f:
            f.truncate(os.path.getsize(dat) - 3)
        res = run_cli("comtrade", self.cfg["BINARY"])
        self.assertEqual(res.returncode, 1)
        self.assertIn("Truncated COMTRADE BINARY", res.stderr)
        self.assertNotIn("Traceback", res.stderr)

    def test_ascii_row_shape_and_digital_state_are_validated(self):
        dat = os.path.splitext(self.cfg["ASCII"])[0] + ".dat"
        rows = ("1,0,100,200,0,1", "1,0,100,200,0,1,0,99",
                "1,0,100,200,0,2,0", "1,0,100,200,0,-1,0")
        for row in rows:
            with self.subTest(row=row):
                with open(dat, "w") as f:
                    f.write(row + "\n")
                res = run_cli("comtrade", self.cfg["ASCII"])
                self.assertEqual(res.returncode, 1, res.stdout + res.stderr)
                self.assertIn("COMTRADE error", res.stderr)
                self.assertNotIn("Traceback", res.stderr)

    def test_nonfinite_samples_are_rejected_before_plotting(self):
        for fmt in ("ASCII", "FLOAT32"):
            for invalid in (float("nan"), float("inf"), -float("inf")):
                with self.subTest(fmt=fmt, invalid=invalid):
                    dat = os.path.splitext(self.cfg[fmt])[0] + ".dat"
                    write_dat(dat, fmt, [(1, 0, invalid, 100, [0, 0, 0])])
                    with self.assertRaisesRegex(ValueError, "non-finite"):
                        ComtradeParser(self.cfg[fmt])
                    res = run_cli("comtrade", self.cfg[fmt])
                    self.assertEqual(res.returncode, 1)
                    self.assertIn("non-finite", res.stderr)
                    self.assertNotIn("Traceback", res.stderr)

    def test_nonfinite_calibration_is_rejected_even_without_samples(self):
        cfg = self.cfg["ASCII"]
        with open(cfg) as stream:
            text = stream.read().replace("V,0.5,1.0", "V,inf,1.0")
        with open(cfg, "w") as stream:
            stream.write(text)
        with self.assertRaisesRegex(ValueError, "non-finite"):
            ComtradeParser(cfg)

    def test_cli_reports_missing_cfg(self):
        res = run_cli("comtrade", os.path.join(self.tmp.name, "missing.cfg"))
        self.assertEqual(res.returncode, 1)
        self.assertIn("COMTRADE error", res.stderr)
        self.assertNotIn("Traceback", res.stderr)


if __name__ == "__main__":
    unittest.main()
