#
# value.py: Value, a bin's 16-bit value in the one scale in use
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
# A bin's value (REQ-SPE-002): the power on the log scale (LogPower) or the
# linear one (Magnitude), whichever `scale` asks for. One scale is computed:
# LogPower gets the elements while `scale` is 0, Magnitude while it is 1, and
# the other gets none and is still (RES-002). Both ways are made 10 elements
# long, the log value delayed by 8 with LogPower's own enable; rank 11 is the
# source. `scale` and `shift` do not change while a frame is in the chain: a
# new set comes into force only when the chain is empty (the stepper).

from migen import If, Mux, Signal
from litex.gen import LiteXModule
from litex.soc.interconnect import stream

from bitqan.dsp import pipeline
from bitqan.dsp.logpower import LOGPOWER_LATENCY, LogPower
from bitqan.dsp.magnitude import MAGNITUDE_LATENCY, Magnitude
from bitqan.spectrum_engine.layouts import SPECTRUM_ENGINE_SHIFT_BITS

# The ranks: the longer of the two ways and the source.
VALUE_LATENCY = MAGNITUDE_LATENCY + 1


class Value(LiteXModule):
    """A bin's power to its 16-bit value in the scale in use.

    Streams:  `sink`, dsp.power(n): the powers; `source`, dsp.value(n):
              the values, the same `pos`, VALUE_LATENCY elements later.
              Neither waits.
    Signals:  `scale` (in), 1 bit: 0 log2 in 1/1024, 1 linear; `shift`
              (in), SPECTRUM_ENGINE_SHIFT_BITS: the linear scale's right shift;
              both registered levels, the settings in force.
    Registers: none.
    Clock domains: one, `sys`, renamed into the port's by its user.

    n: the FFT's size as a power of two.
    """

    def __init__(self, n):
        """Builds the module; the argument is the class's."""
        self.sink = sink = stream.Endpoint(pipeline.power(n))
        self.source = source = stream.Endpoint(pipeline.value(n))
        self.scale = Signal()
        self.shift = Signal(SPECTRUM_ENGINE_SHIFT_BITS)
        self.log = LogPower(n)
        self.linear = Magnitude(n)

        # The stage rule: everything below moves with an element.
        enable = pipeline.clocked(self, sink, source)

        # The elements to the scale in use alone; the other is still.
        self.comb += [
            self.log.sink.power.eq(sink.power),
            self.log.sink.valid.eq(sink.valid & ~self.scale),
            self.linear.sink.power.eq(sink.power),
            self.linear.sink.valid.eq(sink.valid & self.scale),
            self.linear.shift.eq(self.shift),
        ]

        # The log value delayed to the length of the linear way, with the
        # log's own enable.
        log_value = pipeline.delayed(self, self.log.source.value,
                                     MAGNITUDE_LATENCY - LOGPOWER_LATENCY,
                                     self.log.sink.valid)

        # Rank 11: the value of the scale in use; `pos` beside.
        self.sync += If(enable,
            source.value.eq(Mux(self.scale, self.linear.source.value, log_value)),
            source.pos.eq(pipeline.delayed(self, sink.pos, VALUE_LATENCY - 1, enable)),
        )
