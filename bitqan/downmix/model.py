#
# model.py: the downmixers' arithmetic in plain Python: the gateware's widths
# and table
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
# A downmixer (REQ-DMX-001, -002) takes one receive channel's samples, moves
# the band around k fs / 1024 to 0 Hz and decimates it by D = 2^c (c from 2 to
# 5: D 4 to 32) in a CIC filter of four stages, into samples of 16 bits. The
# gateware takes its widths and its table from here.
#
# Fixed point:
#   - the oscillator's phase at instant t is k t mod 1024 (k from -512 to
#     511); the table holds cos and sin of 2 pi p / 1024 for every phase p,
#     18 bits with 17 fractional, rounded half up;
#   - the mixer multiplies the 12-bit sample by cos - j sin:
#     I' = I cos + Q sin, Q' = Q cos - I sin, rounded half up to 4
#     fractional bits (MIX_BITS, 17 bits with the sign);
#   - the CIC's four integrators, ACC_BITS wide, wrap; each adds what the
#     stage before held at the instant before (they are registers in a
#     row), so the value of instant t holds the samples up to t - 3; at
#     the instants that are a multiple of D the value goes through the four
#     combs, each the difference to its input at the output before;
#   - the result, the combs' value shifted right by 4 c + 1, rounded half
#     up: a step of the output is an eighth of the input's, a component's
#     full scale (2048) becomes 16384, half of the 16-bit range, and no
#     input, however large in both components, reaches its end: the
#     mixer's result is at most 2048 sqrt(2) in a component, 23170 out
#     (REQ-DMX-001).
#
# A downmixer starts from rest: all of its state 0, at an instant that is a
# multiple of 1024 (REQ-DMX-002), where the phase of every k is 0.
#
# Two numbers are the packet format's (format.py, FMT-001): the code's
# width, which the field `settings` carries, and the frame, whose 32
# instants are the largest decimation, so that every frame holds a sample
# of every downmixer that is on (REQ-DMX-002). The sample's width is the
# data port's, and a coefficient's width is bitqan/dsp/fixed.py's, which the
# spectrum engine shares (ARCH-026); the table's values are this package's:
# cos and sin times COEF_ONE, rounded half up.

import math

from bitqan.downmix.format import DMX
from bitqan.dsp.fixed import COEF_FRAC, COEF_ONE
from bitqan.rfic.sequence import RFIC_SAMPLE_BITS

# The format's constants by name.
_FORMAT = DMX.constant_values()

PHASE_BITS  = 10                    # 1024 phases, a step of fs / 1024.
PHASES      = 2**PHASE_BITS
MIX_FRAC    = 4                     # Fractional bits of the mixer's result.
MIX_SHIFT   = COEF_FRAC - MIX_FRAC
MIX_BITS    = RFIC_SAMPLE_BITS + MIX_FRAC + 1   # With the sign: |I'| < 2^(11.5).
STAGES      = 4
CODE_BITS   = _FORMAT["code_bits"]  # c, log2 of the decimation; 0: off.
CODE_MIN    = _FORMAT["code_min"]
CODE_MAX    = _FORMAT["frame_instants"].bit_length() - 1    # A frame: 32.
DECIMATIONS = tuple(2**c for c in range(CODE_MIN, CODE_MAX + 1))
ACC_BITS    = MIX_BITS + STAGES * CODE_MAX  # The CIC's growth at 32.
OUT_BITS    = 16
OUT_EXTRA   = 1                     # Shifted right by one more than the gain.

BLOCK       = PHASES                # Settings change at multiples of this.


def code(decimation):
    """c of a decimation, 0 (off) for anything but 4, 8, 16 or 32."""
    return {d: c for c, d in zip(range(CODE_MIN, CODE_MAX + 1), DECIMATIONS)}.get(decimation, 0)


def out_shift(c):
    """The right shift of the combs' value for a decimation of 2^c."""
    return STAGES * c + OUT_EXTRA


def table():
    """(cos, sin) of every phase, as the table holds them."""
    return [(math.floor(COEF_ONE * math.cos(2 * math.pi * p / PHASES) + 0.5),
             math.floor(COEF_ONE * math.sin(2 * math.pi * p / PHASES) + 0.5))
            for p in range(PHASES)]
