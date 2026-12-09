#
# arbiter.py: WireArbiter, the wire in turns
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
# The shared path's arbiter: one whole frame at a time to the wire, the slots'
# and Linux's in a weighted round robin (REQ-NET-004). It is the library's
# BurstArbiter for two lanes, the slots first, with a full register stage
# behind it; it adds nothing of its own. The grant waits NET_BURST_LINGER
# clocks behind a frame for the next of the same burst (ARCH-075); a burst of 0
# for the slots sends only while Linux offers nothing; Linux's burst reaches it
# with 0 already made 1. Both bursts are registers that change together, at
# `net_apply` (ARCH-056); the arbiter reads them when the grant is decided. It
# drops nothing and counts nothing.

from migen import Signal
from litex.gen import LiteXModule
from litex.soc.interconnect import stream

from bitqan.common.burst_arbiter import BurstArbiter
from bitqan.net import frame as net
from bitqan.net import layouts as shared

# The facts: none is read from either lane, none goes to the wire.


class WireArbiter(LiteXModule):
    """Shares the wire between the slots' frames and Linux's, a whole
    frame at a time.

    Streams:  `slots`, of `net.frame`, whole: `slots_tx`; no fact is read.
              `linux`, of `net.frame`, whole: from `LinuxStore`.
              `source`, of `net.frame`, wire: `wire_tx`, no fact; the full
              register stage's.
              Each lane's `ready` is the grant and the stage's `ready`.
    Signals:  in: `slots_burst`, `linux_burst` (NET_BURST_BITS each):
              frames in a row while the other lane waits, as `net_apply`
              committed them, registers of `Registers`.
    Registers: none of the bus.
    Clock domains: one, `sys`.
    """

    def __init__(self):
        """Builds the arbiter; it has no parameter."""
        self.slots = stream.Endpoint(net.frame)
        self.linux = stream.Endpoint(net.frame)
        self.source = stream.Endpoint(net.frame)
        self.slots_burst = Signal(shared.NET_BURST_BITS)
        self.linux_burst = Signal(shared.NET_BURST_BITS)

        # The turns: sinks[0] the slots, sinks[1] Linux.
        self.turns = BurstArbiter(net.frame, shared.NET_BURST_BITS, shared.NET_BURST_LINGER)
        self.comb += [
            self.slots.connect(self.turns.sinks[0], omit=shared.NET_FACTS),
            self.linux.connect(self.turns.sinks[1], omit=shared.NET_FACTS),
            self.turns.bursts[0].eq(self.slots_burst),
            self.turns.bursts[1].eq(self.linux_burst),
        ]

        # IF-002: the full register stage to the wire; no fact passes.
        self.stage = stream.Buffer(net.frame, pipe_valid=True, pipe_ready=True)
        self.comb += [
            self.turns.source.connect(self.stage.sink, omit=shared.NET_FACTS),
            self.stage.source.connect(self.source, omit=shared.NET_FACTS),
        ]
