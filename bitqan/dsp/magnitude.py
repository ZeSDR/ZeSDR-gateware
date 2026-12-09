#
# magnitude.py: Magnitude, a power as its root, shifted and saturated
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
#
# The linear scale of a bin's value (REQ-SPE-002): min(65 535, isqrt(power) >>
# shift), by a shorter way no wider than the result: the root of a number
# shifted right by s bits is the root of the number shifted right by 2 s,
# both rounded down. So rank 1 shifts the power right by 2
# `shift` and keeps its lower 32 bits and whether any bit above them is set;
# ranks 2 to 17 take the root of the 32 bits, one of its bits a rank, digit by
# digit from the top, so that a rank is one comparison and one selection,
# within ARCH-062's limit; rank 18 saturates. No DSP48.
#
# A digit: with the remainder r and the root q so far, r = 4 r + the next
# two bits of y; if r is at least 4 q + 1, r loses that much and q becomes
# 2 q + 1, else q becomes 2 q. After j bits of the root the registers are j
# bits of q, j + 1 of r and the 32 - 2 j bits of y still to come.

from migen import Cat, If, Mux, Signal
from litex.gen import LiteXModule
from litex.soc.interconnect import stream

from bitqan.dsp import fixed, pipeline
from bitqan.spectrum_engine.layouts import SPECTRUM_ENGINE_SHIFT_BITS

# The bits of the shifted power whose root is taken, and the root's.
MAGNITUDE_RADICAND_BITS = 2 * fixed.VALUE_BITS
MAGNITUDE_ROOT_BITS = fixed.VALUE_BITS

# The root's digits a rank: one (ARCH-062); the bits of y a digit takes,
# two.
MAGNITUDE_DIGITS = 1
MAGNITUDE_DIGIT_BITS = 2

# The ranks: the shift, the root's, the saturation.
MAGNITUDE_LATENCY = 1 + MAGNITUDE_ROOT_BITS // MAGNITUDE_DIGITS + 1


class Magnitude(LiteXModule):
    """A power to the linear scale's 16-bit value.

    Streams:  `sink`, dsp.power(n); `source`, dsp.value(n): the values,
              MAGNITUDE_LATENCY elements later; its `pos` is not driven.
              Neither waits.
    Signals:  `shift` (in), SPECTRUM_ENGINE_SHIFT_BITS: the right shift, a
              registered level, taken with each element at rank 1.
    Registers: none.
    Clock domains: one, `sys`, renamed into the port's by its user.

    n: the FFT's size as a power of two, for the layouts.
    """

    def __init__(self, n):
        """Builds the module; the argument is the class's."""
        self.sink = sink = stream.Endpoint(pipeline.power(n))
        self.source = source = stream.Endpoint(pipeline.value(n))
        self.shift = Signal(SPECTRUM_ENGINE_SHIFT_BITS)

        # The stage rule: everything below moves with an element.
        enable = pipeline.clocked(self, sink, source)

        # Rank 1: y, the power shifted right by 2 `shift`, its lower 32
        # bits, and `over`, whether any bit above them is set.
        shifted = Signal(fixed.POWER_BITS)
        self.comb += shifted.eq(sink.power >> Cat(0, self.shift))
        y = Signal(MAGNITUDE_RADICAND_BITS, reset_less=True)
        over = Signal(reset_less=True)
        self.sync += If(enable,
            y.eq(shifted[:MAGNITUDE_RADICAND_BITS]),
            over.eq(shifted[MAGNITUDE_RADICAND_BITS:] != 0),
        )

        # Ranks 2 to 17: a digit of the root a rank. Before the first
        # digit the root and the remainder have no bits.
        q, r = None, None
        for _ in range(MAGNITUDE_ROOT_BITS // MAGNITUDE_DIGITS):
            for _ in range(MAGNITUDE_DIGITS):
                q, r, y = self._digit(q, r, y)
            q, r = self._register(q, enable), self._register(r, enable)
            y = self._register(y, enable) if y is not None else None

        # The last rank: the root, or 65 535 if a bit above the 32 was set.
        late = pipeline.delayed(self, over, MAGNITUDE_ROOT_BITS // MAGNITUDE_DIGITS, enable)
        self.sync += If(enable, source.value.eq(Mux(late, fixed.VALUE_MAX, q)))

    def _digit(self, q, r, y):
        """One digit of the root.

        q, r: the root and the remainder so far, signals, or None before
              the first digit.
        y:    the bits still to come, at least two.
        Returns the next q, r and y, signals of their exact widths; y is
        None after the last digit.
        """
        width = len(q) if q is not None else 0
        rest = len(y) - MAGNITUDE_DIGIT_BITS

        # r = 4 r + the next two bits; the trial 4 q + 1.
        wide = Signal(width + 3)
        trial = Signal(width + 3)
        if q is None:
            self.comb += [wide.eq(y[rest:]), trial.eq(1)]
        else:
            self.comb += [wide.eq(Cat(y[rest:], r)), trial.eq(Cat(1, 0, q))]

        # The digit: 1 if the remainder holds the trial, which it then
        # loses.
        bigger = Signal()
        next_q = Signal(width + 1)
        next_r = Signal(width + 2)
        self.comb += [
            bigger.eq(wide >= trial),
            next_q.eq(Cat(bigger, q) if q is not None else bigger),
            next_r.eq(Mux(bigger, wide - trial, wide)),
        ]
        return next_q, next_r, (y[:rest] if rest else None)

    def _register(self, value, enable):
        """A register of `value`'s width, loaded with it in a clock with
        `enable`. Returns the register."""
        late = Signal(len(value), reset_less=True)
        self.sync += If(enable, late.eq(value))
        return late
