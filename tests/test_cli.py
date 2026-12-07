#!/usr/bin/env python3
"""End-to-end checks for the selsyn command-line entry point."""

import csv
import os
import socket
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def run_cli(*args):
    return subprocess.run(
        [sys.executable, "-m", "tools.selsyn_cli", *args],
        cwd=ROOT, capture_output=True, text=True, timeout=60,
    )


def rms(path, column):
    with open(path, newline="") as f:
        values = [float(row[column]) for row in csv.DictReader(f)]
    return (sum(v * v for v in values) / len(values)) ** 0.5


class TestSimCommand(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def sim(self, fault):
        out = os.path.join(self.tmp.name, f"{fault}.csv")
        res = run_cli("sim", "--duration", "0.05", "--fault", fault, "--output", out)
        return res, out

    def test_known_fault_applies_scenario(self):
        res, out = self.sim("SLG_A")
        self.assertEqual(res.returncode, 0, res.stderr)
        # A bolted phase-A ground fault collapses va and drives ia well above nominal.
        self.assertLess(rms(out, "va"), 60.0)
        self.assertGreater(rms(out, "ia"), 10.0)

    def test_fault_name_is_case_insensitive(self):
        res, out = self.sim("slg_a")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertLess(rms(out, "va"), 60.0)

    def test_unknown_fault_is_rejected(self):
        res, out = self.sim("SLG-A")
        self.assertEqual(res.returncode, 2)
        self.assertIn("invalid choice", res.stderr)
        self.assertFalse(os.path.exists(out))


class TestScadaCommand(unittest.TestCase):
    def test_connection_failure_exits_nonzero(self):
        # Bind and close a socket to get a local port with nothing listening.
        s = socket.socket()
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
        s.close()
        res = run_cli("scada", "--host", "127.0.0.1", "--port", str(port))
        self.assertEqual(res.returncode, 1)
        self.assertIn("Modbus connection error", res.stderr)


if __name__ == "__main__":
    unittest.main()
