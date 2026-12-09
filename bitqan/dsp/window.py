#
# window.py: Window, the Blackman-Harris window on each sample of a frame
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
# The window of the spectrum engine's chain (REQ-SPE-001): each sample times
# the window's coefficient at its position, rounded as fixed.py says, 12 bits
# in and 17 out. The table holds the window's first half,
# fixed.window_half(); the second half is the first mirrored, and the middle
# coefficient, 131 071, is not in the table. Two products of 12 by 19 bits, a
# DSP48 each, the rounding constant in the DSP48's adder.

from migen import If, Memory, Mux, Signal
from litex.gen import LiteXModule
from litex.soc.interconnect import stream

from bitqan.dsp import fixed, pipeline
from bitqan.rfic.sequence import RFIC_SAMPLE_BITS

# The window's ranks: the sample and its coefficient, the products, the
# result.
WINDOW_LATENCY = 3


class Window(LiteXModule):
    """The window on each sample, by its position in its frame.

    Streams:  `sink`, dsp.element(n, 12): the samples, `pos` their place;
              `source`, dsp.element(n, 17): the windowed samples, 4 bits
              behind the point and a guard bit (fixed.IN_BITS), the same
              `pos`, WINDOW_LATENCY elements later. Neither waits.
    Registers: none.
    Clock domains: one, `sys`, renamed into the port's by its user.

    n: the FFT's size as a power of two, fixed.N_MIN to fixed.N_MAX.
    """

    def __init__(self, n):
        """Builds the window; the argument is the class's."""
        fixed.check_n(n)
        size = 2**n
        self.sink = sink = stream.Endpoint(pipeline.element(n, RFIC_SAMPLE_BITS))
        self.source = source = stream.Endpoint(pipeline.element(n, fixed.IN_BITS))

        # The stage rule: everything below moves with an element.
        enable = pipeline.clocked(self, sink, source)

        # The table, read for the position DSP_READ_AHEAD elements ahead:
        # its word p below the middle, M - p above it; the middle's word
        # is never used.
        self.table = Memory(fixed.COEF_BITS, size // 2, init=fixed.window_half(n))
        self.specials += self.table
        ahead = Signal(n)
        address = Signal(n - 1)
        self.comb += [
            ahead.eq(sink.pos + pipeline.DSP_READ_AHEAD),
            If(ahead[n - 1], address.eq(size - ahead)).Else(address.eq(ahead)),
        ]
        word = pipeline.read_ahead(self, self.table, address, enable)

        # Rank 1: the sample and its coefficient, 131 071 in the middle. A
        # coefficient is 18 bits read as unsigned, so a signed operand of
        # 19 bits.
        re = Signal((RFIC_SAMPLE_BITS, True), reset_less=True)
        im = Signal((RFIC_SAMPLE_BITS, True), reset_less=True)
        coef = Signal((fixed.COEF_BITS + 1, True), reset_less=True)
        self.sync += If(enable,
            re.eq(sink.re), im.eq(sink.im),
            coef.eq(Mux(sink.pos == size // 2, fixed.COEF_ONE, word)),
        )

        # Rank 2: the two products with the rounding constant, as the
        # DSP48's multiplier and adder make them.
        shift = fixed.COEF_FRAC - fixed.WINDOWED_FRAC
        width = RFIC_SAMPLE_BITS + fixed.COEF_BITS + 1
        pr = Signal((width, True), reset_less=True)
        pi = Signal((width, True), reset_less=True)
        self.sync += If(enable,
            pr.eq(re * coef + (1 << (shift - 1))),
            pi.eq(im * coef + (1 << (shift - 1))),
        )

        # Rank 3: the source, the products shifted back; `pos` beside.
        self.sync += If(enable,
            source.re.eq(pr >> shift),
            source.im.eq(pi >> shift),
            source.pos.eq(pipeline.delayed(self, sink.pos, WINDOW_LATENCY - 1, enable)),
        )
