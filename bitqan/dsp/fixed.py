#
# fixed.py: the spectrum engine's fixed-point arithmetic: its widths, its
# tables and its order of stages
#
# Copyright (c) 2026 Milosch Meriac <meriac@bitqan.ae>
#    developed at Bitqan Systems Design (bitqan.ae)
#         From Idea to Manufacturable Product
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
#
# SPDX-License-Identifier: Apache-2.0
#
# The arithmetic of the window, the FFT and a bin's value (REQ-SPE-001, -003,
# REQ-SPE-002), in one place and in plain Python: the gateware takes its
# widths, its tables and its order of stages from here.
#
# The FFT is a radix-2^2 decimation in frequency (He and Torkelson, 1996):
# with n = M/2 n1 + M/4 n2 + n3 and k = k1 + 2 k2 + 4 k3,
#
#   X[k] = sum over n3 of H(k1, k2, n3) W_M^(n3 (k1 + 2 k2)) W_(M/4)^(n3 k3)
#   H    = [x(n3) + (-1)^k1 x(n3 + M/2)]
#          + (-j)^(k1 + 2 k2) [x(n3 + M/4) + (-1)^k1 x(n3 + 3M/4)]
#
# so a group of two butterfly stages (the second multiplying by -j where
# k1 is 1) and a twiddle factor W_M^(n3 (k1 + 2 k2)) leave M/4-point
# transforms, done the same way down to 4 points, whose twiddle factors
# are all 1. For odd N one radix-2 stage comes first: a butterfly, then
# W_M^(n k1), then the radix-2^2 groups of M/2 points. stages() lists them.
#
# A stage works on a frame in the order it leaves the stage before: the
# butterfly with delay D takes, in every block of 2 D, the element i and
# the element i + D, and puts their sum at i and their difference at i + D.
# The last stage leaves the bins in bit-reversed order: position p is bin
# p with its N bits reversed.
#
# Fixed point: a sample is 12 bits (two's complement, I and Q), the window's
# coefficients 18 bits with 17 fractional, the windowed sample 16 bits
# with 4 fractional (the product rounded) and a guard bit: IN_BITS. Each
# butterfly grows its result by a bit up to MAX_BITS (a DSP48's 25-bit
# port); past that it halves the result, rounded. Twiddle factors are 18
# bits, 17 fractional; a product is rounded back to the data's width. With
# the guard bit no value can overflow: a complex value grows at most 2 in
# magnitude per butterfly, a twiddle factor does not grow it, and a
# component is at most the magnitude.
#
# Rounding is half up, (v + 2^(s-1)) >> s, in the window, the butterflies
# and the twiddle products; a bin's value truncates (the log's fraction,
# the root, the shift).

import math

from bitqan.rfic.sequence import RFIC_SAMPLE_BITS
from bitqan.spectrum_engine.format import SPECTRUM

# The datagram's constants by name: the largest N and the log scale's
# steps are the format's (FMT-001).
_FORMAT = SPECTRUM.constant_values()

COEF_BITS    = 18                   # A coefficient, signed: the window's,
                                    # a twiddle factor, a downmixer's cos
                                    # and sin.
COEF_FRAC    = 17
COEF_ONE     = 2**COEF_FRAC - 1     # 1.0, as close as 18 bits come.
WINDOWED_FRAC = 4                   # Fractional bits of the windowed sample.
IN_BITS      = RFIC_SAMPLE_BITS + WINDOWED_FRAC + 1    # With the guard bit.
MAX_BITS     = 25                   # A DSP48's wider port.
POWER_BITS   = 2 * MAX_BITS         # |X|^2 of the widest bin, unsigned.
VALUE_BITS   = 16                   # A bin's value; 8-bit bins are its high byte.

# The FFT's sizes, 2^N_MIN to 2^N_MAX points; the largest is the format's.
N_MIN = 6
N_MAX = _FORMAT["fft_size_max"]

# The window: a periodic four-term Blackman-Harris (Harris, 1978),
# sidelobes about -92 dB.
BLACKMAN_HARRIS = (0.35875, 0.48829, 0.14128, 0.01168)

# The log scale: log2 |X|^2 with LOG_FRAC fractional bits, Mitchell's
# approximation: the integer part is the position of the highest set bit,
# the fraction the bits below it as they are (log2(1 + m) taken as m; with
# the fraction cut to 10 bits at most 0.088 too low, 0.26 dB). No table and
# no multiplier.
LOG_FRAC = _FORMAT["log2_steps"].bit_length() - 1

VALUE_MAX = 2**VALUE_BITS - 1


def table_word(low, high):
    """Two coefficients as one word of a memory: `low` in its lower
    COEF_BITS, `high` in the upper, each two's complement."""
    mask = (1 << COEF_BITS) - 1
    return (low & mask) | (high & mask) << COEF_BITS


def check_n(n):
    """Refuses an FFT size 2^n outside N_MIN to N_MAX (ValueError)."""
    if not N_MIN <= n <= N_MAX:
        raise ValueError(f"FFT size 2^{n} outside 2^{N_MIN} to 2^{N_MAX}")


# The window ------------------------------------------------------------------

def coefficient(value):
    """A coefficient in [-1, 1] as 18 bits."""
    return max(-2**COEF_FRAC, min(COEF_ONE, round(value * 2**COEF_FRAC)))


def window_half(n):
    """The window's first M/2 coefficients; the ROM holds these. The window
    is symmetric, w[m] = w[M - m], and w[M/2] is 1."""
    size = 2**n
    a0, a1, a2, a3 = BLACKMAN_HARRIS
    return [coefficient(a0 - a1 * math.cos(2 * math.pi * m / size)
                        + a2 * math.cos(4 * math.pi * m / size)
                        - a3 * math.cos(6 * math.pi * m / size)) for m in range(size // 2)]


# The FFT ---------------------------------------------------------------------

def stages(n):
    """The FFT's stages, in order: ("bf", delay, minus_j) for a butterfly,
    ("tw", block) for a twiddle multiplier over blocks of `block` points."""
    check_n(n)
    out, size = [], 2**n
    if n % 2:
        out += [("bf", size // 2, False), ("tw", size)]
        size //= 2
    while size >= 4:
        out += [("bf", size // 2, False), ("bf", size // 4, True)]
        if size > 4:
            out.append(("tw", size))
        size //= 4
    return out


def widths(n):
    """[(bits in, bits out, halved)] of each butterfly, in order."""
    out, bits = [], IN_BITS
    for stage in stages(n):
        if stage[0] == "bf":
            grown = bits + 1
            out.append((bits, min(grown, MAX_BITS), grown > MAX_BITS))
            bits = min(grown, MAX_BITS)
    return out


def output_bits(n):
    """The width of the FFT's output, each of re and im, at 2^n points."""
    return widths(n)[-1][1]


def exponent(q, n, block):
    """The exponent e of position q's twiddle factor W_block^e: e = n3 (k1
    + 2 k2) after a radix-2^2 group, e = n k1 after the first, radix-2
    stage of odd N."""
    radix2 = n % 2 == 1 and block == 2**n
    bits = block.bit_length() - 1
    k1 = (q >> (bits - 1)) & 1
    if radix2:
        return (q % (block // 2)) * k1
    k2 = (q >> (bits - 2)) & 1
    return (q % (block // 4)) * (k1 + 2 * k2)


def twiddle_table(n, block):
    """The gateware's table for blocks of `block` points: one (re, im) of
    W_block^e per exponent e, from 0 to the largest exponent() of the
    block (block/2 - 1 behind the radix-2 stage, 3 (block/4 - 1) behind a
    pair)."""
    largest = max(exponent(q, n, block) for q in range(block))
    table = []
    for e in range(largest + 1):
        angle = -2 * math.pi * e / block
        table.append((coefficient(math.cos(angle)), coefficient(math.sin(angle))))
    return table
