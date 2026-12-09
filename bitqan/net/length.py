#
# length.py: LengthCount, a frame's bytes against its limits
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
# The shared path's length count: it counts a frame's bytes and says which of
# its limits the frame is over; the one length check of the path, for the
# port's limit and Linux's alike. No count is compared with a limit: each limit
# has a count-down, loaded with the frame's first word as the limit less that
# word's bytes, which every later word takes its bytes off; the frame is over
# the limit once the count is below 0. So a limit is read in a frame's first
# clock alone, and no adder and comparator stand in a frame's path.

from migen import If, Mux, Signal
from litex.gen import LiteXModule
from litex.soc.interconnect import stream

from bitqan.net import frame as net
from bitqan.net import layouts as shared

# A count-down: a limit of 16 bits and its sign.
NET_LENGTH_DOWN_BITS = net.NET_LENGTH_BITS + 1

# The largest length: a frame of more bytes stops there, over every limit.
NET_LENGTH_MAX = 2**net.NET_LENGTH_BITS - 1


class LengthCount(LiteXModule):
    """Counts a frame's bytes and says which of its limits it is over.

    Streams:  `watch`, of `shared.watch`: the frame's words, each a register's
              output; never waits (`ready` is the constant 1).
    Signals:  in: `limit`, a list of `limits` signals of 16 bits, each a
              frame's largest length in bytes, a register of `Registers`,
              read with the frame's first word.
              out, registers that hold from the clock after the frame's
              last word until the next frame's first word is watched, that
              clock included:
              `length`  the frame's bytes, stopping at 65 535;
              `over`    a bit per limit: the frame is longer than it.
    Registers: none of the bus.
    Clock domains: one, `sys`.

    limits: the number of limits: 2 on receive (the port's, Linux's), 1 on
            transmit (Linux's).
    """

    def __init__(self, limits):
        """Builds the count; the argument is the class's."""
        self.watch = stream.Endpoint(shared.watch)
        self.limit = [Signal(net.NET_LENGTH_BITS) for _ in range(limits)]
        # RST-001: the results are datapath registers, loaded with
        # every frame's word 0.
        self.length = Signal(net.NET_LENGTH_BITS, reset_less=True)
        self.over = Signal(limits, reset_less=True)
        watch = self.watch
        first = watch.index == 0
        self.comb += watch.ready.eq(1)

        # The word's bytes, and the length with them, stopping at its
        # largest.
        count = stream.byte_count(watch.be)
        grown = Signal(net.NET_LENGTH_BITS + 1)
        self.comb += grown.eq(self.length + count)
        self.sync += If(watch.valid,
            If(first,
                self.length.eq(count),
            ).Else(
                self.length.eq(Mux(grown > NET_LENGTH_MAX, NET_LENGTH_MAX, grown)),
            ),
        )

        # Per limit, the count-down; its sign, once set, stays for the
        # frame. RST-001: datapath registers, loaded with word 0.
        for n, limit in enumerate(self.limit):
            down = Signal(NET_LENGTH_DOWN_BITS, reset_less=True)
            after = Signal(NET_LENGTH_DOWN_BITS)
            self.comb += after.eq(Mux(first, limit, down) - count)
            self.sync += If(watch.valid,
                down.eq(after),
                self.over[n].eq(after[-1] | ~first & self.over[n]),
            )
