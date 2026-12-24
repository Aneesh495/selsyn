#!/usr/bin/env python3
"""
Selsyn IEEE C37.111 COMTRADE Oscillogram File Viewer and Terminal Visualizer.

Parses IEEE C37.111-1999 / 2013 COMTRADE ASCII and binary files (.CFG and .DAT),
extracts multi-channel analog and digital waveforms, and renders ASCII oscillograms
with sample markers directly in the terminal for rapid fault diagnostics.
"""

import math
import struct
import os
import sys
from typing import Dict, List, Optional, Tuple


class ComtradeChannel:
    def __init__(self, idx: int, name: str, phase: str, unit: str, multiplier: float, offset: float):
        self.idx = idx
        self.name = name
        self.phase = phase
        self.unit = unit
        self.multiplier = multiplier
        self.offset = offset


class ComtradeParser:
    """Parses COMTRADE .CFG and .DAT files."""

    def __init__(self, cfg_path: str, dat_path: Optional[str] = None):
        self.cfg_path = cfg_path
        if dat_path is None:
            base = os.path.splitext(cfg_path)[0]
            self.dat_path = base + ".dat" if os.path.exists(base + ".dat") else base + ".DAT"
        else:
            self.dat_path = dat_path

        self.station_name = ""
        self.rec_dev_id = ""
        self.rev_year = "1999"
        self.total_channels = 0
        self.analog_channels: List[ComtradeChannel] = []
        self.digital_channels: List[str] = []
        self.nominal_freq = 60.0
        self.sample_rates: List[Tuple[float, int]] = []
        self.data_format = "ASCII"

        self.time_stamps_us: List[int] = []
        self.analog_data: Dict[int, List[float]] = {}
        self.digital_data: Dict[int, List[int]] = {}

        self._parse_cfg()
        if os.path.exists(self.dat_path):
            self._parse_dat()

    def _parse_cfg(self) -> None:
        with open(self.cfg_path, "r", encoding="utf-8") as f:
            lines = [line.strip() for line in f if line.strip()]

        # Line 1: Station, DevID, Year
        p1 = [p.strip() for p in lines[0].split(",")]
        self.station_name = p1[0] if len(p1) > 0 else ""
        self.rec_dev_id = p1[1] if len(p1) > 1 else ""
        if len(p1) > 2:
            self.rev_year = p1[2]

        # Line 2: Total Channels, #A, #D
        p2 = [p.strip() for p in lines[1].split(",")]
        self.total_channels = int(p2[0])
        num_a = int(p2[1].rstrip("A"))
        num_d = int(p2[2].rstrip("D"))

        curr_line = 2
        # Analog channel lines
        for i in range(num_a):
            parts = [p.strip() for p in lines[curr_line].split(",")]
            ch_idx = int(parts[0])
            name = parts[1]
            phase = parts[2]
            unit = parts[4]
            a_mult = float(parts[5])
            b_off = float(parts[6])
            if not math.isfinite(a_mult) or not math.isfinite(b_off):
                raise ValueError(f"COMTRADE channel {ch_idx}: non-finite calibration")
            self.analog_channels.append(ComtradeChannel(ch_idx, name, phase, unit, a_mult, b_off))
            self.analog_data[ch_idx] = []
            curr_line += 1

        # Digital channel lines
        for i in range(num_d):
            parts = [p.strip() for p in lines[curr_line].split(",")]
            name = parts[1]
            self.digital_channels.append(name)
            self.digital_data[i] = []
            curr_line += 1

        # Nominal Frequency
        self.nominal_freq = float(lines[curr_line].split(",")[0].strip())
        curr_line += 1

        # Sampling rates
        num_rates = int(lines[curr_line].split(",")[0].strip())
        curr_line += 1
        for _ in range(num_rates):
            parts = [p.strip() for p in lines[curr_line].split(",")]
            srate = float(parts[0])
            end_samp = int(parts[1])
            self.sample_rates.append((srate, end_samp))
            curr_line += 1

        # Timestamp lines (start & trigger)
        curr_line += 2

        # Data format: ASCII or BINARY
        if curr_line < len(lines):
            self.data_format = lines[curr_line].split(",")[0].strip().upper()

    def _parse_dat(self) -> None:
        if self.data_format == "ASCII":
            self._parse_dat_ascii()
        elif self.data_format in ("BINARY", "BINARY32", "FLOAT32"):
            self._parse_dat_binary(self.data_format)
        else:
            raise ValueError(f"Unsupported COMTRADE data format: {self.data_format}")

    def _store_sample(self, time_us: int, analog_raw: List[float], digital_words: List[int]) -> None:
        scaled_values = []
        for ch, raw_val in zip(self.analog_channels, analog_raw):
            scaled = raw_val * ch.multiplier + ch.offset
            if not math.isfinite(raw_val) or not math.isfinite(scaled):
                raise ValueError(f"COMTRADE channel {ch.idx}: non-finite sample")
            scaled_values.append(scaled)
        self.time_stamps_us.append(time_us)
        for ch, scaled in zip(self.analog_channels, scaled_values):
            self.analog_data[ch.idx].append(scaled)
        for d_idx in range(len(self.digital_channels)):
            word = digital_words[d_idx // 16] if d_idx // 16 < len(digital_words) else 0
            self.digital_data[d_idx].append((word >> (d_idx % 16)) & 1)

    def _parse_dat_ascii(self) -> None:
        with open(self.dat_path, "r", encoding="utf-8") as f:
            for line_number, line in enumerate(f, 1):
                line = line.strip()
                if not line:
                    continue
                tokens = [t.strip() for t in line.split(",")]
                expected = 2 + len(self.analog_channels) + len(self.digital_channels)
                if len(tokens) != expected:
                    raise ValueError(f"COMTRADE ASCII row {line_number}: expected {expected} columns, got {len(tokens)}")
                time_us = int(tokens[1])
                tok_idx = 2
                analog = []
                for _ in self.analog_channels:
                    analog.append(float(tokens[tok_idx]))
                    tok_idx += 1
                digital = [int(tokens[tok_idx + d]) for d in range(len(self.digital_channels))]
                if any(value not in (0, 1) for value in digital):
                    raise ValueError(f"COMTRADE ASCII row {line_number}: digital channels must be 0 or 1")
                # ASCII .DAT files list each digital channel as its own 0/1
                # column, so pack them into 16-bit words for the shared path.
                words = [0] * ((len(digital) + 15) // 16)
                for d_idx, d_val in enumerate(digital):
                    words[d_idx // 16] |= d_val << (d_idx % 16)
                self._store_sample(time_us, analog, words)

    def _parse_dat_binary(self, fmt: str) -> None:
        # IEEE C37.111 binary records: sample number (uint32), timestamp
        # (uint32), one value per analog channel, then one uint16 word per
        # 16 digital channels. All fields are little-endian.
        analog_code = {"BINARY": "h", "BINARY32": "i", "FLOAT32": "f"}[fmt]
        num_words = (len(self.digital_channels) + 15) // 16
        record = struct.Struct("<II" + analog_code * len(self.analog_channels) + "H" * num_words)
        with open(self.dat_path, "rb") as f:
            data = f.read()
        offset = 0
        while offset + record.size <= len(data):
            fields = record.unpack_from(data, offset)
            offset += record.size
            time_us = fields[1]
            n_a = len(self.analog_channels)
            analog = [float(v) for v in fields[2:2 + n_a]]
            words = list(fields[2 + n_a:])
            self._store_sample(time_us, analog, words)
        if offset != len(data):
            raise ValueError(
                f"Truncated COMTRADE {fmt} data file {self.dat_path}: "
                f"{len(data) - offset} trailing bytes do not form a complete record"
            )

    def render_ascii_plot(self, channel_idx: int, width: int = 70, height: int = 15) -> str:
        """Render a terminal ASCII oscillogram for the given analog channel."""
        if channel_idx not in self.analog_data or not self.analog_data[channel_idx]:
            return "No data recorded for channel " + str(channel_idx)

        data = self.analog_data[channel_idx]
        ch = next((c for c in self.analog_channels if c.idx == channel_idx), None)
        title = f"{ch.name} ({ch.phase}) [{ch.unit}] - {len(data)} samples" if ch else f"Channel {channel_idx}"

        min_val = min(data)
        max_val = max(data)
        val_range = max_val - min_val if max_val != min_val else 1.0

        # Subsample if necessary
        step = max(1, len(data) // width)
        sub_samples = [data[i] for i in range(0, len(data), step)][:width]

        grid = [[" " for _ in range(len(sub_samples))] for _ in range(height)]

        zero_row = int((0.0 - min_val) / val_range * (height - 1))
        zero_row = min(height - 1, max(0, zero_row))

        # Draw zero centerline
        for col in range(len(sub_samples)):
            grid[height - 1 - zero_row][col] = "."

        # Plot samples
        for col, val in enumerate(sub_samples):
            normalized = (val - min_val) / val_range
            row = int(normalized * (height - 1))
            row = min(height - 1, max(0, row))
            grid[height - 1 - row][col] = "*"

        lines = [f"=== {title} ==="]
        for r in range(height):
            level = max_val - (r / (height - 1)) * val_range
            prefix = f"{level:8.2f} | "
            row_str = "".join(grid[r])
            lines.append(prefix + row_str)

        lines.append("         +" + "-" * len(sub_samples))
        lines.append(f"          t_start: 0.0 ms, t_end: {self.time_stamps_us[-1] / 1000.0:.2f} ms")
        return "\n".join(lines)


if __name__ == "__main__":
    if len(sys.argv) > 1:
        cfg = sys.argv[1]
        parser = ComtradeParser(cfg)
        print(f"Station: {parser.station_name}, Channels: {parser.total_channels}")
        if parser.analog_channels:
            print(parser.render_ascii_plot(1))
    else:
        print("ComtradeParser operational. Pass a .CFG file to view oscillograms.")
