#
# linux_store.py: LinuxStore, Linux's transmit store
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
# The shared path's transmit store: it keeps each of Linux's frames until all
# of it is there, the one place a frame from Linux is stored whole (ARCH-010),
# then sends it its way: nowhere, to a slot on the board, or to the wire's
# arbiter, with its checksums written as it leaves. Its sender can wait, so
# nothing is reserved and nothing is lost (ARCH-013).
#
#   sink -> WaitingFrameQueue (lean) -> FrameGate -> the checksums written
#        -> packet.Dispatcher -> a full register stage a way -> wire, local
#
# The record arrives with a frame's last word and is valid with every word
# behind the queue; the gate, the writing and the dispatcher read it with
# the frame's first word. The event of a counted outcome is given in the
# clock after the frame's last word left the queue's stage:
#   verdict 2  over Linux's limit, dropped        net_linux_tx_dropped
#   verdict 3  names the range, dropped           net_linux_tx_local_dropped
#   verdict 1  to a slot                          net_local_to_slots
#   verdict 0  to the wire                        none: read
#   bad        given up by the DMA, dropped       none: Linux's MAC counts it

from migen import Case, If, Mux
from litex.gen import LiteXModule
from litex.soc.interconnect import packet, stream

from bitqan.common.frame_gate import FrameGate
from bitqan.common.waiting_frame_queue import WaitingFrameQueue
from bitqan.net import frame as net
from bitqan.net import layouts as shared

# The word that holds the IPv4 header's checksum field, lanes 0 and 1.
NET_STORE_HEADER_WORD = net.NET_IPV4_CHECKSUM_PLACE // net.NET_WORD_SIZE

# The two halves of a word that a checksum of 16 bits can take: lanes 0
# and 1, lanes 2 and 3 (`packet_high`).
NET_STORE_HALVES = 2

# The facts that leave by each way: none to the wire, the slot's to it.
NET_STORE_LOCAL_FACTS = {"length", "slot"}


def checksum_bytes(word, value, high):
    """The statements that write a checksum into two lanes of a word, its
    high byte in the lower lane (network order).

    word:  the 32-bit `data` written. value: the 16-bit checksum.
    high:  0 for lanes 0 and 1, 1 for lanes 2 and 3; an int.
    Returns a list of statements."""
    low_lane = 2 * high
    return [
        word[8 * low_lane:8 * low_lane + 8].eq(value[8:16]),
        word[8 * low_lane + 8:8 * low_lane + 16].eq(value[0:8]),
    ]


class LinuxStore(LiteXModule):
    """Keeps each of Linux's frames until it is whole, then sends it its
    way with its checksums written.

    Streams:  `sink`, of `shared.stored`, arriving: from the transmit
              classifier; waits while the store is full.
              `wire`, of `net.frame`, whole: to the wire's arbiter, no
              fact; no gap.
              `local`, of `net.frame`, whole: `local_rx`, with `length`
              and `slot`; no gap.
              `event`, of `shared.count_event`: one word for a frame whose
              outcome is counted, from registers; never waits.
    Registers: none of the bus.
    Clock domains: one, `sys`.
    """

    def __init__(self):
        """Builds the store; it has no parameter."""
        self.sink = stream.Endpoint(shared.stored)
        self.wire = stream.Endpoint(net.frame)
        self.local = stream.Endpoint(net.frame)
        self.event = stream.Endpoint(shared.count_event)

        # The queue: words of 34 bits in block RAM, the records beside them
        # (ARCH-071); its stage gives the record with every word. Whether the
        # frame passes the gate is derived from the record as it goes in, a bit
        # of the record: a frame that is bad, or whose verdict drops it, does
        # not (ARCH-062).
        self.queue = WaitingFrameQueue(shared.queued, shared.NET_LINUX_STORE_SIZE,
                                       shared.NET_LINUX_STORE_FRAMES)
        self.comb += [
            self.sink.connect(self.queue.sink),
            self.queue.sink.passes.eq(~self.sink.bad &
                                      (self.sink.verdict < shared.NET_VERDICT_OVER)),
        ]
        stored = self.queue.source

        # The gate: a frame that does not pass leaves nowhere, a word a
        # clock.
        self.gate = FrameGate(shared.queued)
        self.comb += [
            stored.connect(self.gate.sink),
            self.gate.allow.eq(stored.passes),
        ]
        written = self._write(self.gate.source)
        self._ways(written, self.gate.source.verdict[0])
        self._event(stored)

    def _write(self, kept):
        """The checksums written into a frame's words as they pass, by the
        word's number, counted from the frame's first.

        kept: the gate's source. Returns the written stream, of
        `net.frame`, with `length` and `slot`."""
        written = stream.Endpoint(net.frame)
        number = shared.word_number(self, kept)

        # Every byte passes as it is, but the two fields the record asks
        # for: the header's in word 6, the packet's in its word and lanes.
        self.comb += [
            kept.connect(written, keep={"valid", "ready", "last", "data", "be", "length",
                                        "slot"}),
            If(kept.fill_header & (number == NET_STORE_HEADER_WORD),
                *checksum_bytes(written.data, kept.header_value, 0),
            ),
            If(kept.fill_packet & (number == kept.packet_word),
                Case(kept.packet_high, {
                    high: checksum_bytes(written.data, kept.packet_value, high)
                    for high in range(NET_STORE_HALVES)}),
            ),
        ]
        return written

    def _ways(self, written, to_slot):
        """The dispatcher by the verdict's lowest bit, and a full register
        stage on each way out (IF-002).

        written: the written stream. to_slot: 1 for a frame to a slot."""
        self.wire_stage = stream.Buffer(net.frame, pipe_valid=True, pipe_ready=True)
        self.local_stage = stream.Buffer(net.frame, pipe_valid=True, pipe_ready=True)
        self.dispatcher = packet.Dispatcher(written, [self.wire_stage.sink,
                                                      self.local_stage.sink])
        self.comb += [
            self.dispatcher.sel.eq(to_slot),
            self.wire_stage.source.connect(self.wire, omit=shared.NET_FACTS),
            self.local_stage.source.connect(self.local,
                                            omit=shared.NET_FACTS - NET_STORE_LOCAL_FACTS),
        ]

    def _event(self, stored):
        """The event of a frame whose outcome is counted, in the clock
        after its last word left the queue's stage (LOSS-001).

        stored: the queue's source."""
        left = stored.valid & stored.ready & stored.last
        counted = ~stored.bad & (stored.verdict != shared.NET_VERDICT_WIRE)
        count = Mux(stored.verdict == shared.NET_VERDICT_OVER, shared.NET_COUNT_LINUX_TX_DROPPED,
                Mux(stored.verdict == shared.NET_VERDICT_UNCLAIMED,
                    shared.NET_COUNT_LINUX_TX_LOCAL_DROPPED, shared.NET_COUNT_LOCAL_TO_SLOTS))
        shared.count_event_of(self, self.event, left & counted, count)
