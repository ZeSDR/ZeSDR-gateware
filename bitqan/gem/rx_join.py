#
# rx_join.py: RxJoin, one frame at a time to the DMA, the wire's first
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
# Linux's MAC's RxJoin (ARCH-076): the store's frames and the slots' frames for
# Linux on the board, one whole frame at a time to RxDma. The selection is the
# library's BurstArbiter as a join that prefers the wire, set as the slots'
# join is (ARCH-082): the store's lane with a burst of 1, the on-board lane
# with a burst of 0, `linger` 0. The wire cannot wait and the on-board sender
# can; but the arbiter lets no waiting frame go, so the module's own time-out
# stands in front of the on-board lane: a frame of `local` that is not begun
# within GEM_RX_JOIN_WAIT clocks is dropped and counted, so that the slots'
# frames for the wire behind it are not held (REQ-NET-004).

from migen import If, Signal
from migen.genlib.misc import WaitTimer
from litex.gen import LiteXModule
from litex.soc.interconnect import stream

from bitqan.common.burst_arbiter import BurstArbiter
from bitqan.gem import layouts as gem
from bitqan.net import frame as net

# The arbiter's lanes, their bursts and its one bit of a burst setting.
RX_JOIN_STORE, RX_JOIN_LOCAL = 0, 1
RX_JOIN_STORE_BURST, RX_JOIN_LOCAL_BURST = 1, 0
RX_JOIN_BURST_BITS = 1


class RxJoin(LiteXModule):
    """Gives the DMA one whole frame at a time, the store's first, and
    bounds the wait of a frame of `local`.

    Streams, all in sys:
      store   sink, net.frame, whole: RxStore's source; held while a frame
              of `local` is written, then by the DMA.
      local   sink, net.frame, whole: `linux_local`, a slot's frame for
              Linux, `csum` 3; held until it is begun, at most
              GEM_RX_JOIN_WAIT clocks, then by the DMA.
      source  net.frame, whole, facts `length` and `csum`: one frame at a
              time, never interleaved; a full register stage.
    Signals:
      late    out, a pulse the clock after the last word of a frame of
              `local` that was not begun in time and is dropped.
    Registers: none of the bus. Clock domain: sys.
    """

    def __init__(self):
        """Builds the join."""
        self.store = store = stream.Endpoint(net.frame)
        self.local = local = stream.Endpoint(net.frame)
        self.source = stream.Endpoint(net.frame)
        self.late = Signal()

        # The selection, the arbiter's (COMP-001): the store's lane first,
        # the on-board lane only while the store offers nothing; the
        # bursts are constants.
        self.arbiter = arbiter = BurstArbiter(net.frame, RX_JOIN_BURST_BITS, linger=0)
        self.comb += [
            store.connect(arbiter.sinks[RX_JOIN_STORE]),
            arbiter.bursts[RX_JOIN_STORE].eq(RX_JOIN_STORE_BURST),
            arbiter.bursts[RX_JOIN_LOCAL].eq(RX_JOIN_LOCAL_BURST),
        ]

        # IF-002: the full register stage at the source.
        self.stage = stage = stream.Buffer(net.frame, pipe_valid=True, pipe_ready=True)
        self.comb += [
            arbiter.source.connect(stage.sink),
            stage.source.connect(self.source),
        ]

        # The time-out in front of the on-board lane.
        self._bound(local, arbiter.sinks[RX_JOIN_LOCAL], arbiter.grant != RX_JOIN_LOCAL)

    def _bound(self, local, lane, waits):
        """Passes `local` to the arbiter's `lane` and bounds the wait of
        its frames to GEM_RX_JOIN_WAIT clocks; makes `late`.

        local: the module's sink.
        lane:  the arbiter's sink for it.
        waits: high while the arbiter has not chosen the lane.
        """
        # The timer runs while a frame of `local` waits to be chosen and
        # none of it is being dropped. Once chosen, the frame is begun.
        self.timer = timer = WaitTimer(gem.GEM_RX_JOIN_WAIT)
        dropping = Signal()
        self.comb += timer.wait.eq(local.valid & waits & ~dropping)

        # A frame that is not late is offered to the arbiter; late wins
        # over being chosen, also in the clock the timer is first done.
        self.comb += [
            local.connect(lane, omit={"valid", "ready"}),
            lane.valid.eq(local.valid & ~dropping & ~(timer.done & waits)),
            local.ready.eq(lane.ready | dropping),
        ]

        # A late frame is taken and thrown away to its last word; `late`
        # pulses in the clock after it. The store's frames pass meanwhile.
        dropped = Signal()
        self.comb += dropped.eq(dropping & local.valid & local.last)
        self.sync += [
            self.late.eq(dropped),
            If(dropped,
                dropping.eq(0),
            ).Elif(timer.done & waits,
                dropping.eq(1),
            ),
        ]
