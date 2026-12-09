#
# twiddle.py: Twiddle, the FFT's multiplier by twiddle factors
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
# The twiddle multiplier of the FFT (REQ-SPE-001): each element times W^e, W =
# e^(-2 pi i / B), e by its place q in its block of B points
# (fixed.exponent()), the product rounded as fixed.py says. The table is
# whole: one factor per exponent, fixed.twiddle_table(), B / 2 words behind
# the radix-2 stage and 3 B / 4 - 2 behind a pair, read at e itself. So no
# selection and no negation stand between the table and the DSP48s (RES-001).
#
# Four products of at most 25 by 18 bits, a DSP48 each with its input
# registers. Each sum is written as the DSP48s take it: the rounding
# constant added to the first product in its own DSP48's adder, into its
# output register; the second product in its DSP48's product register,
# and the first's sum added to it into that DSP48's output register. So
# neither sum nor the constant needs an adder of the fabric.

from migen import Cat, If, Memory, Signal, log2_int
from litex.gen import LiteXModule
from litex.soc.interconnect import stream

from bitqan.dsp import fixed, pipeline

# The multiplier's ranks: the operands, the products, the sums.
TWIDDLE_LATENCY = 3


class Twiddle(LiteXModule):
    """The multiplier behind a group of butterflies over blocks of `block`
    points.

    Streams:  `sink` and `source`, dsp.element(n, bits): each element and
              its product with its twiddle factor, the same `pos`,
              TWIDDLE_LATENCY elements later. Neither waits.
    Registers: none.
    Clock domains: one, `sys`, renamed into the port's by its user.

    n:     the FFT's size as a power of two.
    block: B, the points of the blocks: 2^n behind the first butterfly of
           an odd n, else a power of four from 16 to 2^n.
    bits:  the width of `re` and `im`, at most fixed.MAX_BITS.
    """

    def __init__(self, n, block, bits):
        """Builds the multiplier; the arguments are the class's."""
        self.sink = sink = stream.Endpoint(pipeline.element(n, bits))
        self.source = source = stream.Endpoint(pipeline.element(n, bits))
        table = fixed.twiddle_table(n, block)

        # The stage rule: everything below moves with an element.
        enable = pipeline.clocked(self, sink, source)

        # The place DSP_READ_AHEAD elements ahead and its e.
        q = Signal(log2_int(block))
        self.comb += q.eq(sink.pos + pipeline.DSP_READ_AHEAD)
        e = self._exponent(n, block, q)

        # The table, read at e ahead through its output register.
        self.table = Memory(2 * fixed.COEF_BITS, len(table),
                            init=[fixed.table_word(re, im) for re, im in table])
        self.specials += self.table
        word = pipeline.read_ahead(self, self.table, e, enable)

        # Rank 1: the element, and the factor (c, s) as the table gives it.
        a = Signal((bits, True), reset_less=True)
        b = Signal((bits, True), reset_less=True)
        c = Signal((fixed.COEF_BITS, True), reset_less=True)
        s = Signal((fixed.COEF_BITS, True), reset_less=True)
        self.sync += If(enable,
            a.eq(sink.re), b.eq(sink.im),
            Cat(c, s).eq(word),
        )

        # Rank 2: a c and a s with the rounding constant, b s and b c.
        half = 1 << (fixed.COEF_FRAC - 1)
        product = bits + fixed.COEF_BITS
        ac, as_ = (Signal((product + 1, True), reset_less=True) for _ in range(2))
        bs, bc = (Signal((product, True), reset_less=True) for _ in range(2))
        self.sync += If(enable,
            ac.eq(a * c + half), bs.eq(b * s), as_.eq(a * s + half), bc.eq(b * c))

        # Rank 3: the two sums, shifted back to the element's width; `pos`
        # beside.
        re = Signal((product + 1, True))
        im = Signal((product + 1, True))
        self.comb += [re.eq(ac - bs), im.eq(as_ + bc)]
        self.sync += If(enable,
            source.re.eq(re >> fixed.COEF_FRAC),
            source.im.eq(im >> fixed.COEF_FRAC),
            source.pos.eq(pipeline.delayed(self, sink.pos, TWIDDLE_LATENCY - 1, enable)),
        )

    def _exponent(self, n, block, q):
        """e of place `q` (fixed.exponent()): behind the first butterfly of
        an odd n, q mod (B / 2) where k1 is high; else n3 (k1 + 2 k2), at
        most one addition, n3 + 2 n3. Returns the signal."""
        width = log2_int(block)
        e = Signal(width)
        k1 = q[width - 1]
        if n % 2 == 1 and block == 2**n:
            self.comb += If(k1, e.eq(q[:width - 1]))
            return e
        k2 = q[width - 2]
        n3 = q[:width - 2]
        self.comb += If(k1 & k2, e.eq(n3 + (n3 << 1))).Elif(k2, e.eq(n3 << 1)).Elif(k1, e.eq(n3))
        return e
