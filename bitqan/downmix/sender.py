#
# sender.py: Sender, each packet as a payload of slot 2, and the two counts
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
# The downmixers' Sender (REQ-NET-005, -009): each packet from the crossing out
# of the port's clock is mended, admitted, given its header and stored whole
# for slot 2, and what became of it is counted. Built from the library's
# components, in the order a word passes them:
#
#   FrameMend      ends a packet the port's clock can no longer end
#                  (`alive` fell) and passes nothing of a packet whose
#                  first word was lost; a full register stage, so nothing
#                  behind it reaches back into the crossing (IF-002,
#                  ARCH-029)
#   FrameGate      drops a packet whole while the slot is not set, read
#                  with its first word
#   PayloadSender  puts the 16 bytes of the format dmx in front, from the
#                  packet's facts (FMT-001), and counts, sums, stores whole
#                  and forgets in its queue; its source is the module's
#                  (ARCH-018)
#
# What became of each packet leaves as three pulses, which the register
# module counts (LOSS-001): a payload kept, a packet the gate dropped, a
# payload the queue forgot.
#
# A packet counts once: the words left of a packet the mend ended are
# dropped uncounted, and a packet the gate dropped never reaches the
# queue. The mend's own `cut` is not counted: the packet it ends is
# forgotten and counted by the queue.

from migen import Signal
from litex.gen import LiteXModule
from litex.soc.interconnect import stream

from bitqan.common.frame_gate import FrameGate
from bitqan.common.frame_mend import FrameMend
from bitqan.common.payload_queue import PAYLOAD_LANES
from bitqan.common.payload_sender import PayloadSender
from bitqan.downmix import layouts, packets
from bitqan.downmix.format import DMX
from bitqan.slots.layouts import slot_tx

# The queue: 8 192 words and 64 payloads.
DMX_QUEUE_DEPTH = 8192
DMX_QUEUE_FRAMES = 64


class Sender(LiteXModule):
    """Each packet as a payload of slot 2.

    Streams:  `sink`, layout downmix.packet, of the "starting" kind: the
              packets from the crossing's sys side; its `ready` from the
              mend's registers. `source`, layout slots.slot_tx: whole
              payloads with `length` and `sum`, without a gap; the queue's
              register stage.
    Signals:  `set` (in): slot 2's status.set, a register of the slots.
              `alive` (in): mode.alive, a register of the data port.
              `kept`, `gate_dropped`, `queue_dropped` (out): one clock
              each, from the components' registers: a payload kept, a
              packet the gate dropped, a payload the queue forgot; the
              register module counts them.
    Registers: none (they are Registers').
    Clock domains: sys.
    """

    def __init__(self):
        """Builds the mend, the gate and the PayloadSender, and joins
        them."""
        self.sink = stream.Endpoint(layouts.packet)
        self.source = stream.Endpoint(slot_tx)
        self.set = Signal()
        self.alive = Signal()

        # The mend, a full stage, behind the crossing; then the gate.
        self.mend = mend = FrameMend(layouts.packet, may_hold=True)
        self.gate = gate = FrameGate(layouts.packet)
        self.comb += [
            self.sink.connect(mend.sink),
            mend.alive.eq(self.alive),
            mend.source.connect(gate.sink),
            gate.allow.eq(self.set),
        ]

        # The PayloadSender of the format's header: the facts as the
        # header's fields, `be` tied to ones; `begin` ends here, as `last`
        # delimits behind the mend. Its queue takes every word and keeps
        # the payload whole or forgets it.
        self.payload = payload = PayloadSender(DMX, DMX_QUEUE_DEPTH, DMX_QUEUE_FRAMES)
        sink = payload.sink
        self.comb += [
            sink.valid.eq(gate.source.valid),
            gate.source.ready.eq(sink.ready),
            sink.last.eq(gate.source.last),
            sink.data.eq(gate.source.data),
            sink.be.eq((1 << PAYLOAD_LANES) - 1),
            sink.error.eq(gate.source.error),
            sink.type.eq(packets.DMX_TYPE),
            sink.frames.eq(gate.source.frames),
            sink.settings.eq(gate.source.settings),
            sink.counter.eq(gate.source.counter),
        ]

        self.comb += payload.source.connect(self.source)

        # What became of a packet, for the register module's counts.
        self.kept = payload.kept
        self.gate_dropped = gate.dropped
        self.queue_dropped = payload.dropped
