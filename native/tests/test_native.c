/**
 * Copyright (C) 2026 Aneesh Krishna
 *
 * Licensed under the Apache License, Version 2.0 (the "License");
 * you may not use this file except in compliance with the License.
 * You may obtain a copy of the License at
 *
 *     http://www.apache.org/licenses/LICENSE-2.0
 *
 * Unless required by applicable law or agreed to in writing, software
 * distributed under the License is distributed on an "AS IS" BASIS,
 * WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
 * See the License for the specific language governing permissions and
 * limitations under the License.
 */

#include "selsyn_native.h"
#include <stdio.h>
#include <stdlib.h>
#include <math.h>
#include <assert.h>
#include <stdint.h>

#ifndef M_PI
#define M_PI 3.14159265358979323846
#endif

void test_crc16(void) {
    printf("[RUN] test_crc16...\n");
    const uint8_t test_vector[] = "123456789";
    uint16_t crc = selsyn_crc16_ccitt(test_vector, 9);
    assert(crc == 0x29B1);
    printf("  [PASS] CRC-CCITT vector: 0x%04X\n", crc);
}

void test_fortescue(void) {
    printf("[RUN] test_fortescue...\n");
    /* Balanced 120V system: Va = 120<0, Vb = 120<-120, Vc = 120<+120 */
    selsyn_complex_t va = {120.0, 0.0};
    selsyn_complex_t vb = {-60.0, -120.0 * 0.8660254037844386};
    selsyn_complex_t vc = {-60.0, 120.0 * 0.8660254037844386};

    selsyn_sequence_t seq = selsyn_fortescue_decompose(va, vb, vc);

    assert(fabs(seq.v1.real - 120.0) < 1e-4);
    assert(fabs(seq.v1.imag) < 1e-4);
    assert(fabs(seq.v2.real) < 1e-4);
    assert(fabs(seq.v2.imag) < 1e-4);
    assert(fabs(seq.v0.real) < 1e-4);
    assert(fabs(seq.v0.imag) < 1e-4);

    double vuf = selsyn_compute_vuf(seq.v1, seq.v2);
    assert(vuf < 0.001);
    printf("  [PASS] Fortescue balanced sequence decomposed, VUF = %.4f%%\n", vuf);
}

void test_rdft(void) {
    printf("[RUN] test_rdft...\n");
    selsyn_rdft_state_t state;
    size_t window_size = 64;
    double f_fund = 60.0;
    double f_samp = 3840.0; /* 64 samples per cycle */

    int rc = selsyn_rdft_init(&state, window_size, f_fund, f_samp);
    assert(rc == 0);

    /* Feed 2 full cycles of pure 120V RMS sine wave */
    double v_peak = 120.0 * sqrt(2.0);
    selsyn_complex_t last_phasor = {0.0, 0.0};
    for (size_t i = 0; i < 128; i++) {
        double theta = 2.0 * M_PI * f_fund * (double)i / f_samp;
        double s = v_peak * cos(theta);
        last_phasor = selsyn_rdft_update(&state, s);
    }

    double mag = sqrt(last_phasor.real * last_phasor.real + last_phasor.imag * last_phasor.imag);
    assert(fabs(mag - 120.0) < 0.1);
    selsyn_rdft_free(&state);
    printf("  [PASS] RDFT tracking steady-state phasor magnitude: %.3f V\n", mag);
}

static void test_rdft_off_bin(void) {
    enum { WINDOW = 9, SAMPLES = 32 };
    const double frequency = 5.0;
    const double sample_rate = 48.0;
    const double theta = 2.0 * M_PI * frequency / sample_rate;
    const double scale = sqrt(2.0) / WINDOW;
    double samples[SAMPLES];
    selsyn_rdft_state_t state;
    assert(selsyn_rdft_init(&state, WINDOW, frequency, sample_rate) == 0);

    for (size_t index = 0; index < SAMPLES; index++) {
        samples[index] = cos(0.34 * (double)index) + 0.12 * (double)(index % 4);
        selsyn_complex_t actual = selsyn_rdft_update(&state, samples[index]);
        double real = 0.0;
        double imag = 0.0;
        for (size_t age = 0; age < WINDOW && age <= index; age++) {
            const double phase = theta * (double)(age + 1);
            real += samples[index - age] * cos(phase);
            imag += samples[index - age] * sin(phase);
        }
        assert(fabs(actual.real - real * scale) < 1e-12);
        assert(fabs(actual.imag - imag * scale) < 1e-12);
    }
    selsyn_rdft_free(&state);
    puts("  [PASS] Off-bin sliding transform matches direct summation");
}

static int16_t read_i16_le(const uint8_t* p) {
    return (int16_t)(uint16_t)(p[0] | (p[1] << 8));
}

void test_comtrade_pack(void) {
    printf("[RUN] test_comtrade_pack...\n");
    uint8_t buf[8 + 2 * 8];
    const double values[7] = {12.5, -12.5, 1e6, -1e6, 1e12, -1e12, NAN};
    const double mults[7] = {0.5, 0.5, 1.0, 1.0, 1.0, 1.0, 1.0};
    const double offs[7] = {0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0};
    const uint16_t digital[1] = {0xA55A};

    size_t n = selsyn_comtrade_pack_record(buf, 0x01020304u, 0xAABBCCDDu,
                                           values, mults, offs, 7, digital, 1);
    assert(n == 8 + 2 * 7 + 2);
    /* Sample number and timestamp are little-endian. */
    assert(buf[0] == 0x04 && buf[1] == 0x03 && buf[2] == 0x02 && buf[3] == 0x01);
    assert(buf[4] == 0xDD && buf[5] == 0xCC && buf[6] == 0xBB && buf[7] == 0xAA);
    /* In-range values scale by the multiplier. */
    assert(read_i16_le(buf + 8) == 25);
    assert(read_i16_le(buf + 10) == -25);
    /* Values beyond int16 saturate with the right sign. */
    assert(read_i16_le(buf + 12) == 32767);
    assert(read_i16_le(buf + 14) == -32768);
    /* Values beyond int32 must saturate too, not wrap or flip sign. */
    assert(read_i16_le(buf + 16) == 32767);
    assert(read_i16_le(buf + 18) == -32768);
    /* NaN has no meaningful sample value; it encodes as 0. */
    assert(read_i16_le(buf + 20) == 0);
    /* Digital word follows the analog channels. */
    assert(buf[22] == 0x5A && buf[23] == 0xA5);

    /* A zero multiplier encodes as 0 instead of dividing by zero. */
    const double zero_mult[1] = {0.0};
    n = selsyn_comtrade_pack_record(buf, 1, 2, values, zero_mult, offs, 1, NULL, 0);
    assert(n == 10);
    assert(read_i16_le(buf + 8) == 0);
    printf("  [PASS] COMTRADE record layout, scaling and saturation\n");
}

int main(void) {
    printf("=== Selsyn Native C DSP Acceleration Test Suite ===\n");
    test_crc16();
    test_fortescue();
    test_rdft();
    test_rdft_off_bin();
    test_comtrade_pack();
    printf("=== All C DSP Tests Passed Cleanly ===\n");
    return 0;
}
