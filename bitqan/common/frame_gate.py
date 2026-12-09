#
# frame_gate.py: FrameGate, whole frames passed or dropped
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
# The library's FrameGate: a decision read with a frame's first word holds to
# its last, so that a block drops a whole frame by a fact it has with the first
# word without ever making the stream in front of it wait (LOSS-001).
# Upstream's stream.Gate works by words and cuts a frame in two. It has no
# register in the stream: it stands inside a module, in front of that module's
# register stage or queue.

from migen import If, Mux, Signal
from litex.gen import LiteXModule
from litex.soc.interconnect import stream


class FrameGate(LiteXModule):
    """Passes or drops whole frames by `allow`, read with each frame's
    first word.

    Streams:  `sink` and `source`, both of `layout`. While a frame passes,
              sink and source are connected; while one is dropped, the
              source offers nothing and `sink.ready` is high. The words
              reach the source whatever the decision: only `valid` and
              `ready` read it.
    Signals:  `allow` (in): read in the clock a frame's first word is
              first offered; high passes the frame. A register's output.
              `dropped` (out): high for the one clock in which a dropped
              frame's last word is taken: the drop's counter's event.
    Registers: none.
    Clock domains: one, `sys` (renamed by its user where needed).

    layout: the stream's layout.
    """

    def __init__(self, layout):
        """Builds the gate; the argument is the class's."""
        self.sink = stream.Endpoint(layout)
        self.source = stream.Endpoint(layout)
        self.allow = Signal()
        self.dropped = Signal()

        # The decision of the frame under way: `held` once its first word
        # was offered, until its last word is taken; `passing` the answer.
        held = Signal()
        passing = Signal()
        decision = Signal()
        self.comb += decision.eq(Mux(held, passing, self.allow))

        # The words pass as they are; the decision steers `valid` and
        # `ready` alone, so that it stands in front of no bit of the
        # payload (ARCH-062).
        # Passing, the source offers the sink's words; dropping, it offers
        # nothing and the sink is drained.
        self.comb += [
            self.sink.connect(self.source, omit={"valid", "ready"}),
            self.source.valid.eq(self.sink.valid & decision),
            self.sink.ready.eq(~decision | self.source.ready),
        ]
        self.comb += self.dropped.eq(self.sink.valid & self.sink.last & ~decision)

        # Keep the answer from the first word offered to the last taken.
        self.sync += If(self.sink.valid & self.sink.ready & self.sink.last,
            held.eq(0),
        ).Elif(self.sink.valid & ~held,
            held.eq(1),
            passing.eq(self.allow),
        )
