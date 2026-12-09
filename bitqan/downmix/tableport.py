#
# tableport.py: one read port of the downmixers' table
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
# One read port of the downmixers' table, TablePort: the memory's read with its
# output register (IF-002).

from migen import Signal
from litex.gen import LiteXModule
from litex.soc.interconnect import stream

from bitqan.downmix import layouts
from bitqan.dsp import fixed, pipeline


class TablePort(LiteXModule):
    """One read port of the table with its output register.

    Streams:  `sink`, layout downmix.phase, never waits: a phase to look
              up; its `valid` is the read enable. `source`, layout
              downmix.wave, never waits: its cos and sin two clocks later.
    Registers: none.
    Clock domains: one, `sys` (renamed by the block to the port's clock).

    memory: the table's memory, which this port reads.
    """

    def __init__(self, memory):
        """Builds the port's logic; the argument is the class's."""
        self.sink = stream.Endpoint(layouts.phase)
        self.source = stream.Endpoint(layouts.wave)

        # Clock n + 1: the memory's own read register has the word, read
        # only for a phase offered (RES-002). Clock n + 2: the output
        # register has it, enabled by the valid bit that travels beside it.
        read = Signal()
        self.sync += [read.eq(self.sink.valid), self.source.valid.eq(read)]
        word = pipeline.registered_read(self, memory, self.sink.phase, self.sink.valid, read)
        self.comb += [
            self.source.cos.eq(word[:fixed.COEF_BITS]),
            self.source.sin.eq(word[fixed.COEF_BITS:]),
        ]
