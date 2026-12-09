#
# logpower.py: LogPower, a power as log2 in 1/1024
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
# The log scale of a bin's value (REQ-SPE-002), as fixed.py defines it:
# log2 in 1/1024 by Mitchell's approximation, the place e of the power's
# highest set bit as the integer part and the 10 bits below it as the fraction;
# at most 0.088 below log2 of the power. A priority encoder and a shifter: no
# table, no DSP48. `pos` is carried by Value, which holds this module.

from migen import Cat, If, Signal, bits_for
from litex.gen import LiteXModule
from litex.soc.interconnect import stream

from bitqan.dsp import fixed, pipeline

# The ranks: the highest bit, the value.
LOGPOWER_LATENCY = 2


class LogPower(LiteXModule):
    """A power to the log scale's 16-bit value.

    Streams:  `sink`, dsp.power(n); `source`, dsp.value(n): the values,
              LOGPOWER_LATENCY elements later; its `pos` is not driven.
              Neither waits.
    Registers: none.
    Clock domains: one, `sys`, renamed into the port's by its user.

    n: the FFT's size as a power of two, for the layouts.
    """

    def __init__(self, n):
        """Builds the module; the argument is the class's."""
        bits = fixed.POWER_BITS
        frac = fixed.LOG_FRAC
        self.sink = sink = stream.Endpoint(pipeline.power(n))
        self.source = source = stream.Endpoint(pipeline.value(n))

        # The stage rule: everything below moves with an element.
        enable = pipeline.clocked(self, sink, source)

        # Rank 1: e, the place of the highest set bit (0 for a power of 0
        # or 1), and the power beside it.
        highest = Signal(bits_for(bits - 1))
        self.comb += [If(sink.power[k], highest.eq(k)) for k in range(bits)]
        e = Signal(bits_for(bits - 1), reset_less=True)
        held = Signal(bits, reset_less=True)
        self.sync += If(enable, e.eq(highest), held.eq(sink.power))

        # Rank 2: e and the 10 bits below the highest set bit.
        normal = Signal(bits + frac)
        self.comb += normal.eq((held << frac) >> e)
        self.sync += If(enable, source.value.eq(Cat(normal[:frac], e)))
