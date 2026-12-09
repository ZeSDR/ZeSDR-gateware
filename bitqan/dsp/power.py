#
# power.py: Power, the squared magnitude of each bin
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
# The power of each bin (REQ-SPE-002): re^2 + im^2, fixed.POWER_BITS unsigned,
# from which both scales are made (logpower.py, magnitude.py). A component is
# at most 2^24 in magnitude, so the sum is at most 2^49.
#
# A cascade of four DSP48 (RES-001): each component x is split into its low 17
# bits, unsigned, and the signed rest, x = 2^17 h + l, so that
#
#   re^2 + im^2 = (re l_re + im l_im) + 2^17 (re h_re + im h_im)
#
# The two low products are summed in the second DSP48's adder; that sum,
# shifted right by 17, is added to the first high product in the third,
# and the second high product to that in the fourth: the shift of 17 is
# the DSP48's own cascade (PCIN >> 17), so no adder of the fabric stands
# in the sum. The lowest 17 bits of the power are those of the low sum.
# Each DSP48 has its input and output registers; the operands of the later
# ones are delayed beside the cascade.

from migen import Cat, If, Signal
from litex.gen import LiteXModule
from litex.soc.interconnect import stream

from bitqan.dsp import fixed, pipeline

# The ranks: the components, then one DSP48 of the cascade each.
POWER_LATENCY = 5

# The low part of a component: a DSP48's 18-bit port with its sign 0.
POWER_SPLIT = 17


class Power(LiteXModule):
    """The squared magnitude of each bin the FFT leaves.

    Streams:  `sink`, dsp.element(n, fixed.output_bits(n)): the bins,
              more than POWER_SPLIT bits a component; `source`,
              dsp.power(n): their powers, the same `pos`, POWER_LATENCY
              elements later. Neither waits.
    Registers: none.
    Clock domains: one, `sys`, renamed into the port's by its user.

    n: the FFT's size as a power of two.
    """

    def __init__(self, n):
        """Builds the module; the argument is the class's."""
        bits = fixed.output_bits(n)
        self.sink = sink = stream.Endpoint(pipeline.element(n, bits))
        self.source = source = stream.Endpoint(pipeline.power(n))

        # The stage rule: everything below moves with an element.
        enable = pipeline.clocked(self, sink, source)

        # Rank 1: the components; and the copies each later DSP48 takes.
        re = Signal((bits, True), reset_less=True)
        im = Signal((bits, True), reset_less=True)
        self.sync += If(enable, re.eq(sink.re), im.eq(sink.im))
        im_2 = pipeline.delayed(self, im, 1, enable)
        re_3 = pipeline.delayed(self, re, 2, enable)
        im_4 = pipeline.delayed(self, im, 3, enable)

        # Ranks 2 and 3: the low products, the second added to the first.
        low_bits = 2 * bits + 2
        low_re = Signal((low_bits, True), reset_less=True)
        low_sum = Signal((low_bits, True), reset_less=True)
        self.sync += If(enable,
            low_re.eq(re * self._low(re)),
            low_sum.eq(im_2 * self._low(im_2) + low_re),
        )

        # Ranks 4 and 5: the high products, on the low sum shifted by 17;
        # the low sum's lowest 17 bits beside.
        high_bits = 2 * bits - POWER_SPLIT + 2
        high_re = Signal((high_bits, True), reset_less=True)
        high_sum = Signal((high_bits, True), reset_less=True)
        lowest = Signal(POWER_SPLIT, reset_less=True)
        lowest_5 = Signal(POWER_SPLIT, reset_less=True)
        self.sync += If(enable,
            high_re.eq(re_3 * self._high(re_3) + (low_sum >> POWER_SPLIT)),
            lowest.eq(low_sum[:POWER_SPLIT]),
            high_sum.eq(im_4 * self._high(im_4) + high_re),
            lowest_5.eq(lowest),
        )

        # The source: the power from the two registers; `pos` beside.
        self.comb += source.power.eq(Cat(lowest_5, high_sum))
        self.sync += If(enable,
            source.pos.eq(pipeline.delayed(self, sink.pos, POWER_LATENCY - 1, enable)),
        )

    def _low(self, component):
        """A component's lowest POWER_SPLIT bits as a signed operand whose
        sign is 0. Returns the signal."""
        low = Signal((POWER_SPLIT + 1, True))
        self.comb += low.eq(component[:POWER_SPLIT])
        return low

    def _high(self, component):
        """A component's bits above POWER_SPLIT, signed. Returns the
        signal."""
        high = Signal((len(component) - POWER_SPLIT, True))
        self.comb += high.eq(component[POWER_SPLIT:])
        return high
